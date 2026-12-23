# SDK 2018.3 XSCT: build software/main.c twice, plain and with CORRUPT_WEIGHT.
# Arguments: HDF, new workspace folder, source folder. Touches no hardware.
proc build {} {
    if {$::argc != 3} {error "Expected HDF WORKSPACE SOURCES"}
    lassign $::argv hdf workspace sources
    if {[file exists $workspace]} {error "Choose a fresh workspace"}
    setws $workspace
    createhw -name hw -hwspec $hdf
    createbsp -name bsp -hwproject hw -proc ps7_cortexa9_0 -os standalone
    foreach {app symbol} {test {} fault CORRUPT_WEIGHT} {
        createapp -name $app -hwproject hw -bsp bsp -proc ps7_cortexa9_0 -os standalone -lang C -app {Empty Application}
        importsources -name $app -path $sources
        configapp -app $app build-config release
        configapp -app $app -add compiler-misc {-Wall -Wextra -Werror}
        if {$symbol ne ""} {configapp -app $app -add define-compiler-symbols $symbol}
    }
    projects -build -type all
    foreach app {test fault} {
        set elf $workspace/$app/Release/$app.elf
        if {![file isfile $elf] || [file size $elf] == 0} {error "Missing $elf"}
    }
    puts "SDK_BUILD_COMPLETED [version]"
}
if {[catch {build} message options]} {
    puts "ERROR: SDK build failed: $message"
    puts [dict get $options -errorinfo]
    exit 1
}
exit 0
