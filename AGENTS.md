# Repository working conventions

- Write all new code comments, documentation, script messages and Git text in English.
- Conversation with the user may use Italian.
- Use Vivado and Vitis 2022.2 for all new Alveo hardware builds and calibration.
  Verify the tool banners and reused XO provenance before running vendor tools.
  The [Alveo toolchain policy](fpga/TOOLCHAIN.md) covers historical data and platform selection.
- Use the pinned Ferrandi Ramulator 2.1 revision for all new simulation runs.
  Verify the installed library before launching a replay or co-simulation.
- Keep generated FPGA artifacts under ignored build directories.
- Do not alter the inputs, logs or temporary files of an active build.
- Server modifications are performed by the user unless the user explicitly changes
  the read-only restriction for the assistant. Provide commands or patches instead.
