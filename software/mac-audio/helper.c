// The connection between the Bridge and the hidden sides of the RedPhone audio drivers.
//
// stdin:  frames of 640 bytes, 16-bit samples at 16 kHz, for the application that uses RedPhone Microphone.
// stdout: 'S' and one byte (1 if an application uses RedPhone Microphone), or 'A' and one frame from RedPhone Speaker.
// The devices run only while an application uses the microphone. The end of stdin stops the program.
// The application selects the rate of the devices. A change by this program would interrupt the application.

#include <AudioToolbox/AudioToolbox.h>
#include <CoreAudio/CoreAudio.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

enum { RATE = 16000, FRAME = 320, SIZE = 1 << 14, START = 4 * FRAME, MOST = 10 * FRAME };

typedef struct {
    float samples[SIZE];
    atomic_uint head, tail;  // Written and read samples
} Ring;

static Ring to_mic, from_speaker;
static int playing;  // The microphone started after a short buffer.
static AudioDeviceID mic, mic_bridge, speaker_bridge;
static AudioConverterRef to_device, from_device;

static unsigned level(Ring *ring) { return atomic_load(&ring->head) - atomic_load(&ring->tail); }

static void push(Ring *ring, const float *samples, unsigned count) {
    unsigned head = atomic_load(&ring->head);
    if (level(ring) + count > SIZE) return;
    for (unsigned i = 0; i < count; i++) ring->samples[(head + i) % SIZE] = samples[i];
    atomic_store(&ring->head, head + count);
}

static void pop(Ring *ring, float *samples, unsigned count) {
    unsigned tail = atomic_load(&ring->tail);
    for (unsigned i = 0; i < count; i++) samples[i] = ring->samples[(tail + i) % SIZE];
    atomic_store(&ring->tail, tail + count);
}

static AudioDeviceID find(const char *uid) {
    AudioDeviceID device = kAudioObjectUnknown;
    CFStringRef name = CFStringCreateWithCString(NULL, uid, kCFStringEncodingUTF8);
    AudioObjectPropertyAddress address = {kAudioHardwarePropertyTranslateUIDToDevice, kAudioObjectPropertyScopeGlobal, 0};
    UInt32 size = sizeof device;
    AudioObjectGetPropertyData(kAudioObjectSystemObject, &address, sizeof name, &name, &size, &device);
    CFRelease(name);
    if (device == kAudioObjectUnknown) {
        fprintf(stderr, "The device %s does not exist.\n", uid);
        exit(2);
    }
    return device;
}

static Float64 rate_of(AudioDeviceID device) {
    AudioObjectPropertyAddress address = {kAudioDevicePropertyNominalSampleRate, kAudioObjectPropertyScopeGlobal, 0};
    Float64 rate = 0;
    UInt32 size = sizeof rate;
    AudioObjectGetPropertyData(device, &address, 0, NULL, &size, &rate);
    return rate;
}

static void check(OSStatus status, const char *action) {
    if (status) fprintf(stderr, "Cannot %s: error %d.\n", action, (int)status);
}

static void set_converter(AudioConverterRef *converter, Float64 from, Float64 to) {
    AudioStreamBasicDescription source = {
        .mSampleRate = from, .mFormatID = kAudioFormatLinearPCM, .mFormatFlags = kAudioFormatFlagsNativeFloatPacked,
        .mBytesPerPacket = 4, .mFramesPerPacket = 1, .mBytesPerFrame = 4, .mChannelsPerFrame = 1, .mBitsPerChannel = 32};
    AudioStreamBasicDescription target = source;
    target.mSampleRate = to;
    if (*converter) AudioConverterDispose(*converter);
    *converter = NULL;
    check(AudioConverterNew(&source, &target, converter), "convert the sample rate");
}

static int in_use(void) {
    AudioObjectPropertyAddress address = {kAudioDevicePropertyDeviceIsRunningSomewhere, kAudioObjectPropertyScopeGlobal, 0};
    UInt32 running = 0, size = sizeof running;
    AudioObjectGetPropertyData(mic, &address, 0, NULL, &size, &running);
    return running != 0;
}

// Give the converter the samples of the phone, or silence without them.
static OSStatus phone_samples(AudioConverterRef converter, UInt32 *count, AudioBufferList *data,
                              AudioStreamPacketDescription **unused, void *context) {
    static float samples[4096];
    if (*count > 4096) *count = 4096;
    if (!playing && level(&to_mic) >= START) playing = 1;
    if (playing && level(&to_mic) > MOST) atomic_fetch_add(&to_mic.tail, FRAME);  // The clock of the phone is faster.
    if (playing && level(&to_mic) < *count) playing = 0;  // Collect a new buffer.
    if (playing) pop(&to_mic, samples, *count);
    else memset(samples, 0, *count * sizeof(float));
    data->mBuffers[0].mData = samples;
    data->mBuffers[0].mDataByteSize = *count * sizeof(float);
    return 0;
}

static OSStatus play(AudioObjectID device, const AudioTimeStamp *now, const AudioBufferList *input,
                     const AudioTimeStamp *input_time, AudioBufferList *output, const AudioTimeStamp *output_time, void *data) {
    UInt32 count = output->mBuffers[0].mDataByteSize / sizeof(float);  // The drivers have one channel.
    return AudioConverterFillComplexBuffer(to_device, phone_samples, NULL, &count, output, NULL);
}

typedef struct { const AudioBuffer *buffer; } Block;

static OSStatus device_samples(AudioConverterRef converter, UInt32 *count, AudioBufferList *data,
                               AudioStreamPacketDescription **unused, void *context) {
    Block *block = context;
    if (!block->buffer) {
        *count = 0;
        return 1;  // No more samples now. The converter keeps its state.
    }
    data->mBuffers[0] = *block->buffer;
    *count = block->buffer->mDataByteSize / sizeof(float);
    block->buffer = NULL;
    return 0;
}

static OSStatus record(AudioObjectID device, const AudioTimeStamp *now, const AudioBufferList *input,
                       const AudioTimeStamp *input_time, AudioBufferList *output, const AudioTimeStamp *output_time, void *data) {
    float samples[4096];
    Block block = {&input->mBuffers[0]};
    UInt32 count = 4096;
    AudioBufferList result = {1, {{1, sizeof samples, samples}}};
    AudioConverterFillComplexBuffer(from_device, device_samples, &block, &count, &result, NULL);
    push(&from_speaker, samples, count);
    return 0;
}

static void send(char kind, const void *data, size_t size) {
    unsigned char message[1 + 2 * FRAME];
    message[0] = kind;
    memcpy(message + 1, data, size);
    for (size_t sent = 0; sent < size + 1;) {
        ssize_t count = write(STDOUT_FILENO, message + sent, size + 1 - sent);
        if (count <= 0) exit(0);
        sent += count;
    }
}

static void *read_frames(void *data) {
    short frame[FRAME];
    float samples[FRAME];
    while (fread(frame, sizeof frame, 1, stdin) == 1) {
        for (int i = 0; i < FRAME; i++) samples[i] = frame[i] / 32768.0f;
        push(&to_mic, samples, FRAME);
    }
    exit(0);
}

int main(int count, char **names) {
    if (count != 4) {
        fprintf(stderr, "Usage: helper <microphone> <hidden side of the microphone> <hidden side of the speaker>\n");
        return 1;
    }
    mic = find(names[1]), mic_bridge = find(names[2]), speaker_bridge = find(names[3]);
    AudioDeviceIOProcID play_id, record_id;
    check(AudioDeviceCreateIOProcID(mic_bridge, play, NULL, &play_id), "open the microphone");
    check(AudioDeviceCreateIOProcID(speaker_bridge, record, NULL, &record_id), "open the speaker");
    pthread_t reader;
    pthread_create(&reader, NULL, read_frames, NULL);
    unsigned char active = 2, reported = 2;
    Float64 mic_rate = 0, speaker_rate = 0;
    for (;;) {
        unsigned char wanted = in_use();
        int changed = wanted && (rate_of(mic_bridge) != mic_rate || rate_of(speaker_bridge) != speaker_rate);
        if (active == 1 && (!wanted || changed)) {
            AudioDeviceStop(mic_bridge, play_id), AudioDeviceStop(speaker_bridge, record_id);
            active = 0;
        }
        if (wanted != reported) send('S', &wanted, 1);
        reported = wanted;
        if (wanted && active != 1) {
            mic_rate = rate_of(mic_bridge), speaker_rate = rate_of(speaker_bridge);
            set_converter(&to_device, RATE, mic_rate), set_converter(&from_device, speaker_rate, RATE);
            atomic_store(&to_mic.tail, atomic_load(&to_mic.head));
            atomic_store(&from_speaker.tail, atomic_load(&from_speaker.head));
            playing = 0;
            check(AudioDeviceStart(mic_bridge, play_id), "start the microphone");
            check(AudioDeviceStart(speaker_bridge, record_id), "start the speaker");
        }
        active = wanted;
        while (level(&from_speaker) >= FRAME) {
            float samples[FRAME];
            short frame[FRAME];
            pop(&from_speaker, samples, FRAME);
            for (int i = 0; i < FRAME; i++) {
                float value = samples[i] > 1 ? 1 : samples[i] < -1 ? -1 : samples[i];
                frame[i] = value * 32767;
            }
            send('A', frame, sizeof frame);
        }
        usleep(active ? 5000 : 100000);
    }
}
