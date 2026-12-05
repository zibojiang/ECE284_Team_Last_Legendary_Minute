# Project: VGGNet on 2D systolic array and mapping on Cyclone IV GX

 

## Part1. Train VGG16 with quantization-aware training 

- Train for 4-bit input activation and 4-bit weight to achieve >90% accuracy.

- But, this time, squeeze (reduce) a certain convolution layer to be narrow such as input channel number: 8 and output channel number: 8.

- Also, remove the batch normalization layer after the squeezed convolution.

    - e.g., replace "conv -> relu -> batchnorm" with "conv -> relu"

- This layer will be mapped on your 8x8 2D systolic array. Thus, reducing to 8 channels helps your layer's mapping in an array nicely without tiling.

- This time, compute your "psum_recovered" such as HW4_prob2 including ReLU and compare with your prehooked input for the next layer (instead of your computed psum_ref).

- Unlike the HW4_prob2, your "psum_recovered" should be identical (the error is $< 10^{-5}$) to the next layer's prehooked input as the prehooked data includes the quantization error for both input and weight (whereas your "computed_ref" in HW4_prob2 included only weight quantization error as you computed by "un-quantized input * quantized weight" at that time).

- [hint] I recommend not placing the squeezed Conv layer at too early layer position because the early layer's feature map size (nij) is large incurring long verification cycles.

    - (recommended location: around 27-th layer, e.g., features[27])

- Measure of success: accuracy >90% with 8 input/output channels for one layer at least + error < $10^{-5}$ for psum_recorvered

 

## Part2. Complete RTL core design connecting following blocks: 

- 2D array with mac units

- Scratchpad memories for 1. activation & weight SRAM, and 2. psum SRAM (for psum you might need multiple banks)

- L0 and output FIFO (Note you do not use IFIFO in this project because the weight will be given from west to east via L0)

- Special function processor (for accumulation and ReLU)

- [hint] Make a core.v, which includes corelet.v and SRAM memories (use your SRAM behavioral .v file from HW7.

- On the other hand, a corelet.v includes all the other blocks other than SRAMs.

    - As only corelet.v will be applied on the FPGA board, the above hierarchy helps Part5.

- Measure of success: Completion of your entire core design, and no compilation error after all the connection

 

## Part3. Test bench generation to run following stages: 

- Please use the testbench template (core_tb.v in the "project" directory in git)

- Your testbench has accessibility to the ports of your core.v (So, your testbench is a sort of controller)

- Complete the following stages:

    1. L1 scratchpad loading for weight and activation (e.g., from DRAM, which is emulated by your testbench)

    2. Kernel data loading to PE register (via L0)

    3. L0 data loading

    4. Execution with PEs 

    5. psum movement to L1 scratchpad (via OFIFO)

    6. Accumulation in SFU and store back to psum SRAM

    7. ReLU in SFU and store back to psum SRAM

- Measure of success: Implementation of all above stages without compilation error including your all Verilog + testbench

     

## Part4. Verification 

- Generating text stimulus vector (input.txt, weight.txt) and expected output (psum.txt) text files for the squeezed layer as you did in HW7.

- Apply the stimulus text file to your testbench (core_tb.v) to run all the stages described in Part3.

- Verify your results are the same as the expected output text file.

- Measure of success: generation of your stimulus and expected output files, and zero verification error compared psum.txt

 

## Part5. Mapping on FPGA (Cyclone IV GX EP4CGX150DF31I7AD)  

- Map your corelet.v (not core.v) on FPGA via Quartus Prime 19.1

- Complete synthesis and placement/route.

- Measure your frequency at the slow corner.

- Measure your power with a 20% input activity factor. 

- Note this is not frequency competition. This is just for students to go through the entire step.

- Measure of success: reporting the final frequency + power numbers

 

## Part6. $+\alpha$ 

- Add anything else for example:

    1. any techniques that you learn from the course, or

    2. technique from your own idea, or

    3. thorough verification, e.g., for multiple layers or tiled layers, or

    4. mapping other networks, e.g., ResNet / NLP, or

    5. reconfiguration between weight and output stationary, or

    6. scalable design, e.g., multi-core for tiled layer processing, or

    7. others.

                

## Part7. Presentation and Report 

- There is no strict format for presentation other than following:

- Presentation length: XX min (without interrupt) + YY min Q&A

- @ ZZ min, hard stop by the next team. (Stopwatch will be given at the front row of class)   

- Focus on your unique strength (+alpha part)

- Skip general intro / general motivation, e.g., the importance of low power machine learning implementation, which everyone knows

- Explain the idea concisely and prove the efficacy

- Summary table to show:

    1. Frequency, power, accuracy specs

    2. Verification result

    3. Benefit of your idea

        

NOTE: Report needs to be submitted while the presentation is not needed.
The report needs to be documented with proper explanations for each part of the project. Keep the explanations precise.
The report should have what is done, what results are observed, and what is your inference for each part of the project.
There is no minimum limit on the report. But the max limit is 4 pages. So add your inferences, results accordingly.
 If your report is more pictorial and graphical, then you can make up to 5 pages. 