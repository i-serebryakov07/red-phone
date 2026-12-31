## Generic working rules

### Language

- Write all saved artifacts in English, whatever language the owner uses in the chat.
- Apply this rule to documents, code, comments, file names, labels, data files, and commit messages.
- Keep Russian text only when the content needs it. Examples are speech phrases, test input, and exact transcripts.

### Repository layout

- Put code that runs on the Mac in `software/`.
- Put circuits, parts, and printed models in `hardware/`.
- Put all ESP32 code and firmware notes in `hardware/firmware/`.
- Put shared documents in `docs/`.
- Do not put generated files in the repository root.

### Writing

- Use the `asd-ste100` skill for project documentation and agent instructions.
- Apply strict mode to agent instructions.
- Follow the skill’s explanatory text rules for READMEs and product or technical descriptions.
- Use short sentences, active voice, and simple tenses.
- Give one instruction per sentence.
- Keep instructions under 20 words and descriptions under 25 words.
- Use consistent terms.
- Do not use semicolons.
- Preserve facts, conditions, and uncertainty.

### Working style

- Follow YAGNI, DRY, and KISS.
- Reuse existing code, helpers, libraries, and patterns when they meet current needs.
- Use platform features or existing libraries for standard tasks.
- Add only what current requirements need.
- Avoid unnecessary abstractions, dependencies, configuration, boilerplate, and infrastructure.
- Follow the project’s established documentation structure.
- Write documents for outside readers. Leave out session notes, handoffs, and personal details.
- Keep settled decisions separate from proposals and open questions.
- Update documentation when product or technical decisions change.

### Questions and architecture

- Ask questions instead of guessing about architecture decisions.
- Offer a few clear answer options when you ask a question.

### Planning

- In Plan mode, ask questions to resolve unclear requirements, constraints, and decisions.
- Work with the user until the plan is complete and you resolve all known questions.
- Offer a few clear answer options with each question when possible.
- At the start of implementation, save the plan text to `docs/plan/${date}-${plan-title}.md`.
- Do not commit plans. Git ignores `docs/plan/`.

### Verification

- Choose checks that match the change.
- Add focused tests for critical logic or behavior you cannot check by other means.
- Do not add test infrastructure or aim for full coverage by default.

### Bench work

- Read `hardware/station/build.md` and `hardware/station/assembly.md` before you help with the station hardware.
- Keep the Mermaid scheme in `hardware/station/build.md` as the reference for the circuit.
- Update this scheme and `hardware/station/solder_board.py` after each circuit change.

### Commits

- Commit each substantial, coherent work chunk after completing its relevant checks.
- Do not wait for a separate commit request.
- Keep unrelated changes in separate commits.
- Exclude credentials, local settings, and generated artifacts.
- Report each commit and any remaining verification gaps.
