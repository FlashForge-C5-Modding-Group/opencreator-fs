# Sourced by scripts/01-fixnan.sh and scripts/07-usb.sh (kept out of scripts/
# so startup.sh doesn't run it).
#
# kernel_package prints the FlashForge kernel package that is running,
# recognised by its build banner. After a FlashForge update
# /usr/prog/PROGRAM/kernel/ can hold the old package too, and writing the old
# package's legacy-NaN address flips another byte of the running kernel. An
# unknown banner falls back to the newest package folder.
kernel_package() {
    case "$(cat /proc/version 2>/dev/null)" in
        *"#1 SMP PREEMPT Wed Sep 16 09:24:52 CST 2026"*) echo 2.0.8 ;;
        *"#6 SMP PREEMPT Tue Aug 25 10:37:57 CST 2026"*) echo 2.0.7 ;;
        *"#156 SMP PREEMPT Mon Jul 20 22:18:57 PDT 2026"*) echo 2.0.6 ;;
        *"#126 SMP PREEMPT Mon Oct 28 18:48:28 PDT 2024"*) echo 2.0.1 ;;
        *) ls /usr/prog/PROGRAM/kernel/ 2>/dev/null | sort | tail -n 1 ;;
    esac
}
