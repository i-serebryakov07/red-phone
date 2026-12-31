#include "ble.h"

#include <string.h>

#include "esp_check.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#define NAME "RedPhone"
#define RECEIVE_BYTES 4096 // About 450 ms of compressed sound
#define PAIRING_LIMIT_US 60000000
#define REFUSED_SHOW_US 10000000

// 2f1b0001-6d0e-4c57-9a35-5245d0f0e001 is the service. The input and the output have 0002 and 0003.
#define REDPHONE_UUID(number) \
    BLE_UUID128_INIT(0x01, 0xe0, 0xf0, 0xd0, 0x45, 0x52, 0x35, 0x9a, 0x57, 0x4c, 0x0e, 0x6d, number, 0x00, 0x1b, 0x2f)
static const ble_uuid128_t service_uuid = REDPHONE_UUID(1);
static const ble_uuid128_t input_uuid = REDPHONE_UUID(2);
static const ble_uuid128_t output_uuid = REDPHONE_UUID(3);

// The NimBLE task writes these variables. The other tasks read them.
static volatile uint16_t connection = BLE_HS_CONN_HANDLE_NONE;
static volatile bool secure;     // Encrypted with a key from a pairing with a code
static volatile bool subscribed; // The Mac wants the output.
static volatile bool paired;
static volatile bool enabled = true;
static volatile bool shows_code;
static volatile unsigned code;
static volatile unsigned connection_count;
static int64_t volatile connected_us;
static int64_t volatile refused_us;

static uint8_t own_address_type;
static uint16_t output_handle;
static StreamBufferHandle_t received;
static nvs_handle_t storage;
static bool storage_open;

void ble_store_config_init(void); // NimBLE has no header for it.

static int on_gap_event(struct ble_gap_event *event, void *arg);

static int on_input(uint16_t handle, uint16_t attribute, struct ble_gatt_access_ctxt *context, void *arg)
{
    if (context->op != BLE_GATT_ACCESS_OP_WRITE_CHR || !secure) {
        return BLE_ATT_ERR_UNLIKELY;
    }
    // A full buffer drops the rest. The CRC finds the damage.
    for (struct os_mbuf *part = context->om; part; part = SLIST_NEXT(part, om_next)) {
        xStreamBufferSend(received, part->om_data, part->om_len, 0);
    }
    return 0;
}

static int on_output(uint16_t handle, uint16_t attribute, struct ble_gatt_access_ctxt *context, void *arg)
{
    return BLE_ATT_ERR_UNLIKELY; // The output only sends notifications.
}

static const struct ble_gatt_svc_def services[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &service_uuid.u,
        .characteristics = (struct ble_gatt_chr_def[]){
            {
                .uuid = &input_uuid.u,
                .access_cb = on_input,
                .flags = BLE_GATT_CHR_F_WRITE_NO_RSP | BLE_GATT_CHR_F_WRITE_ENC | BLE_GATT_CHR_F_WRITE_AUTHEN,
            },
            {
                .uuid = &output_uuid.u,
                .access_cb = on_output,
                .val_handle = &output_handle,
                .flags = BLE_GATT_CHR_F_NOTIFY | BLE_GATT_CHR_F_NOTIFY_INDICATE_ENC |
                         BLE_GATT_CHR_F_NOTIFY_INDICATE_AUTHEN,
            },
            {0},
        },
    },
    {0},
};

static void update_paired(void)
{
    int count = 0;
    ble_store_util_count(BLE_STORE_OBJ_TYPE_PEER_SEC, &count);
    paired = count > 0;
}

static void advertise(void)
{
    if (!enabled) {
        return;
    }
    const struct ble_hs_adv_fields fields = {
        .flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP,
        .uuids128 = &service_uuid,
        .num_uuids128 = 1,
        .uuids128_is_complete = 1,
    };
    const struct ble_hs_adv_fields response = {
        .name = (const uint8_t *)NAME,
        .name_len = strlen(NAME),
        .name_is_complete = 1,
    };
    const struct ble_gap_adv_params params = {
        .conn_mode = BLE_GAP_CONN_MODE_UND,
        .disc_mode = BLE_GAP_DISC_MODE_GEN,
        .itvl_min = BLE_GAP_ADV_ITVL_MS(100),
        .itvl_max = BLE_GAP_ADV_ITVL_MS(150),
    };
    ble_gap_adv_set_fields(&fields);
    ble_gap_adv_rsp_set_fields(&response);
    ble_gap_adv_start(own_address_type, NULL, BLE_HS_FOREVER, &params, on_gap_event, NULL);
}

static void refuse(uint16_t handle)
{
    refused_us = esp_timer_get_time();
    ble_gap_terminate(handle, BLE_ERR_AUTH_FAIL);
}

static void on_encryption(uint16_t handle, int status)
{
    struct ble_gap_conn_desc peer;
    shows_code = false;
    if (ble_gap_conn_find(handle, &peer) != 0) {
        return;
    }
    if (status != 0) {
        ble_gap_terminate(handle, BLE_ERR_AUTH_FAIL);
        return;
    }
    if (!peer.sec_state.encrypted || !peer.sec_state.authenticated) {
        // A pairing without the code does not count.
        ble_store_util_delete_peer(&peer.peer_id_addr);
        refuse(handle);
        return;
    }
    secure = true;
    // A sound packet goes each 20 ms in both directions. macOS accepts 15 ms at the least.
    const struct ble_gap_upd_params params = {
        .itvl_min = BLE_GAP_CONN_ITVL_MS(15),
        .itvl_max = BLE_GAP_CONN_ITVL_MS(15),
        .latency = 0,
        .supervision_timeout = BLE_GAP_SUPERVISION_TIMEOUT_MS(3000),
    };
    ble_gap_update_params(handle, &params);
}

static void show_code(uint16_t handle, int action)
{
    if (paired || action != BLE_SM_IOACT_DISP) {
        refuse(handle);
        return;
    }
    code = esp_random() % 1000000;
    shows_code = true;
    struct ble_sm_io io = {.action = BLE_SM_IOACT_DISP, .passkey = code};
    ble_sm_inject_io(handle, &io);
}

static int on_gap_event(struct ble_gap_event *event, void *arg)
{
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status != 0) {
            advertise();
            break;
        }
        if (!enabled) { // The Mac connected while the user turned Bluetooth off.
            ble_gap_terminate(event->connect.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
            break;
        }
        secure = subscribed = false;
        connected_us = esp_timer_get_time();
        connection = event->connect.conn_handle;
        ++connection_count;
        ble_gap_set_data_len(connection, 251, 2120); // One sound packet then fits into one radio packet.
        ble_gap_security_initiate(connection);
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        connection = BLE_HS_CONN_HANDLE_NONE;
        secure = subscribed = shows_code = false;
        ++connection_count;
        update_paired();
        advertise();
        break;
    case BLE_GAP_EVENT_ADV_COMPLETE:
        advertise();
        break;
    case BLE_GAP_EVENT_ENC_CHANGE:
        on_encryption(event->enc_change.conn_handle, event->enc_change.status);
        break;
    case BLE_GAP_EVENT_PARING_COMPLETE:
        update_paired();
        break;
    case BLE_GAP_EVENT_SUBSCRIBE:
        if (event->subscribe.attr_handle == output_handle) {
            subscribed = event->subscribe.cur_notify;
        }
        break;
    case BLE_GAP_EVENT_PASSKEY_ACTION:
        show_code(event->passkey.conn_handle, event->passkey.params.action);
        break;
    case BLE_GAP_EVENT_REPEAT_PAIRING:
        // The Mac lost its key. The user must hold the button, because this can also be another device.
        refuse(event->repeat_pairing.conn_handle);
        return BLE_GAP_REPEAT_PAIRING_IGNORE;
    }
    return 0;
}

static void on_sync(void)
{
    ESP_ERROR_CHECK(ble_hs_util_ensure_addr(0));
    ESP_ERROR_CHECK(ble_hs_id_infer_auto(0, &own_address_type));
    update_paired();
    advertise();
}

static void run_host(void *arg)
{
    nimble_port_run();
}

void ble_init(void)
{
    esp_err_t err = nvs_flash_init(); // It keeps the key of the Mac.
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    uint8_t stored;
    storage_open = nvs_open("ble", NVS_READWRITE, &storage) == ESP_OK;
    if (storage_open && nvs_get_u8(storage, "on", &stored) == ESP_OK) {
        enabled = stored;
    }
    received = xStreamBufferCreate(RECEIVE_BYTES, 1);
    configASSERT(received);

    ESP_ERROR_CHECK(nimble_port_init());
    ble_hs_cfg.sync_cb = on_sync;
    ble_hs_cfg.store_status_cb = ble_store_util_status_rr;
    ble_hs_cfg.sm_io_cap = BLE_SM_IO_CAP_DISP_ONLY;
    ble_hs_cfg.sm_bonding = 1;
    ble_hs_cfg.sm_mitm = 1;
    ble_hs_cfg.sm_sc = 1;
    ble_hs_cfg.sm_our_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_hs_cfg.sm_their_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    ESP_ERROR_CHECK(ble_gatts_count_cfg(services));
    ESP_ERROR_CHECK(ble_gatts_add_svcs(services));
    ESP_ERROR_CHECK(ble_svc_gap_device_name_set(NAME));
    ble_store_config_init();
    nimble_port_freertos_init(run_host);
}

ble_state_t ble_state(void)
{
    if (shows_code) {
        return BLE_CODE;
    }
    if (secure) {
        return BLE_CONNECTED;
    }
    if (refused_us && esp_timer_get_time() - refused_us < REFUSED_SHOW_US) {
        return BLE_REFUSED;
    }
    return paired ? BLE_WAITING : BLE_NOT_PAIRED;
}

unsigned ble_code(void)
{
    return code;
}

bool ble_paired(void)
{
    return paired;
}

bool ble_enabled(void)
{
    return enabled;
}

void ble_set_enabled(bool on)
{
    enabled = on;
    uint16_t handle = connection;
    if (on) {
        advertise();
    } else {
        ble_gap_adv_stop();
        refused_us = 0;
        if (handle != BLE_HS_CONN_HANDLE_NONE) {
            ble_gap_terminate(handle, BLE_ERR_REM_USER_CONN_TERM); // The Mac sees the end of the connection.
        }
    }
    if (storage_open && nvs_set_u8(storage, "on", on) == ESP_OK) {
        nvs_commit(storage);
    }
}

void ble_forget(void)
{
    uint16_t handle = connection;
    if (handle != BLE_HS_CONN_HANDLE_NONE) {
        ble_gap_terminate(handle, BLE_ERR_REM_USER_CONN_TERM);
    }
    ble_store_clear();
    refused_us = 0;
    paired = false;
}

unsigned ble_connection(void)
{
    return connection_count;
}

size_t ble_read(uint8_t *data, size_t size)
{
    uint16_t handle = connection;
    if (handle != BLE_HS_CONN_HANDLE_NONE && !secure && esp_timer_get_time() - connected_us > PAIRING_LIMIT_US) {
        connected_us = esp_timer_get_time();
        ble_gap_terminate(handle, BLE_ERR_REM_USER_CONN_TERM); // Do not let a stranger hold the connection.
    }
    return xStreamBufferReceive(received, data, size, 0);
}

void ble_write(const uint8_t *data, size_t length)
{
    uint16_t handle = connection;
    if (!secure || !subscribed || handle == BLE_HS_CONN_HANDLE_NONE) {
        return;
    }
    struct os_mbuf *buffer = ble_hs_mbuf_from_flat(data, length);
    if (buffer) {
        ble_gatts_notify_custom(handle, output_handle, buffer);
    }
}
