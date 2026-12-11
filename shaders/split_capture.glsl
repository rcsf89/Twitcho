//!HOOK MAIN
//!BIND HOOKED
//!SAVE TWITCHO_ORIG
//!DESC Twitcho - Capture Original Frame for Before/After Split Comparison

vec4 hook() {
    return HOOKED_tex(HOOKED_pos);
}
