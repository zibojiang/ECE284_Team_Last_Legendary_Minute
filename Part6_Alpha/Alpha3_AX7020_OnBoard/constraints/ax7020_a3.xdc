# ALINX AX7020 (XC7Z020-2CLG400I) pins used by the Alpha3 PL self-test.
# Copied from ALINX course_s1_fpga 01_led/led.xdc and 06_key_test/key.xdc and
# checked against the AX7020 user manual V2.2 (sections 5.2, 7.6, 7.7):
#   PL_GCLK 50 MHz U18 (MRCC); PL LED1..4 M14 M15 K16 J16 (BANK35, lit at logic 0);
#   PL KEY1 N15, KEY2 N16 (active low).
set_property PACKAGE_PIN U18 [get_ports sys_clk]
set_property IOSTANDARD LVCMOS33 [get_ports sys_clk]
create_clock -period 20.000 -name sys_clk [get_ports sys_clk]

set_property PACKAGE_PIN N15 [get_ports {key_n[0]}]
set_property PACKAGE_PIN N16 [get_ports {key_n[1]}]
set_property IOSTANDARD LVCMOS33 [get_ports {key_n[*]}]

set_property PACKAGE_PIN M14 [get_ports {led_n[0]}]
set_property PACKAGE_PIN M15 [get_ports {led_n[1]}]
set_property PACKAGE_PIN K16 [get_ports {led_n[2]}]
set_property PACKAGE_PIN J16 [get_ports {led_n[3]}]
set_property IOSTANDARD LVCMOS33 [get_ports {led_n[*]}]

# Keys are asynchronous (synchronized in RTL); LEDs are static indicators.
set_false_path -from [get_ports {key_n[*]}]
set_false_path -to [get_ports {led_n[*]}]
