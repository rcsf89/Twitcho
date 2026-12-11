//!HOOK MAIN
//!BIND HOOKED
//!BIND TWITCHO_ORIG
//!DESC Twitcho - Split-Screen Before (Left) vs Enhanced (Right)

vec4 hook() {
    if (HOOKED_pos.x < 0.499) {
        return TWITCHO_ORIG_tex(HOOKED_pos);
    }
    if (HOOKED_pos.x < 0.501) {
        return vec4(0.66, 0.44, 1.0, 1.0);
    }
    return HOOKED_tex(HOOKED_pos);
}
