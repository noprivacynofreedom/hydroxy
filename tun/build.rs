fn main() {
    // Look for DLLs only in the Windows system folder, never next to the program or in the current folder.
    println!("cargo:rustc-link-arg=/DEPENDENTLOADFLAG:0x800");
}
