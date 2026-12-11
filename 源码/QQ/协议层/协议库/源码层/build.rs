// 编译 Skype SILK SDK（SKP_SILK_SRC）+ silk_decode 包装层。
// SDK 是纯 C 参考实现，decode 需要的那些 .c 全编（内部相互依赖，一起编最稳）。
fn main() {
    let mut c = cc::Build::new();
    c.include("csrc/silk/SKP_SILK_SRC")
     .include("csrc/silk/interface")
     .include("csrc/silk")
     .warnings(false)
     .flag_if_supported("-w")
     .flag_if_supported("-fno-strict-aliasing")
     .define("SKP_USE_C99", None);

    // 编译 SDK 全部 .c + 包装层
    for entry in std::fs::read_dir("csrc/silk/SKP_SILK_SRC").unwrap() {
        let p = entry.unwrap().path();
        if p.extension().map(|e| e == "c").unwrap_or(false) {
            c.file(&p);
        }
    }
    c.file("csrc/silk/silk_decode.c");
    c.compile("silk_dec");

    println!("cargo:rerun-if-changed=csrc/silk");
}
