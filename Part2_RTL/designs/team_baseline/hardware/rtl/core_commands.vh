// Public command/response protocol shared by the core and its testbench.
// A command is accepted on a rising edge when cmd_valid && cmd_ready.
// Every accepted command produces exactly one rsp_valid pulse. Commands are
// serialized, but previously launched MAC operations continue in the pipeline.
`ifndef ECE284_CORE_COMMANDS_VH
`define ECE284_CORE_COMMANDS_VH

`define CMD_XWRITE       4'h1 // XMEM[cmd_addr] <- cmd_data.
`define CMD_L0_PUSH      4'h2 // Read XMEM[cmd_addr], then enqueue its 8 lanes.
`define CMD_LOAD_WEIGHT  4'h3 // Pop L0; load the selected PE column cmd_col.
`define CMD_EXECUTE      4'h4 // Pop L0; launch one activation vector.
`define CMD_STORE_PSUM   4'h5 // Pop one aligned OFIFO vector into PMEM[addr].
`define CMD_ACC_CLEAR    4'h6 // Clear all eight SFU accumulator lanes.
`define CMD_ACCUMULATE   4'h7 // SFU accumulator += PMEM[cmd_addr].
`define CMD_STORE_ACC    4'h8 // PMEM[cmd_addr] <- SFU accumulator.
`define CMD_RELU         4'h9 // Read, apply ReLU, and write back PMEM[addr].
`define CMD_PREAD        4'ha // Return PMEM[cmd_addr] in rsp_data.
`define CMD_FENCE        4'hb // Wait until the systolic pipeline is empty.

`define ERR_OK           4'h0
`define ERR_BAD_CMD      4'h1
`define ERR_L0_EMPTY     4'h2
`define ERR_L0_FULL      4'h3
`define ERR_OUTPUT_FULL  4'h4
`define ERR_OUTPUT_EMPTY 4'h5
`define ERR_INTERNAL     4'h6 // Unexpected OFIFO overflow; reset to recover.

`endif
