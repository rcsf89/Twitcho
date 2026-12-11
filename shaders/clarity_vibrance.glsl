//!HOOK MAIN
//!BIND HOOKED
//!DESC Twitcho - Micro-Contrast Clarity & Natural Vibrance

vec4 hook() {
    vec2 pos = HOOKED_pos;
    vec2 pt  = HOOKED_pt;

    vec4 src = HOOKED_tex(pos);
    vec3 col = src.rgb;

    // Wide local neighborhood for micro-contrast (clarity without edge ringing)
    vec3 blur = (
        HOOKED_tex(pos + pt * vec2(-2.0,  0.0)).rgb +
        HOOKED_tex(pos + pt * vec2( 2.0,  0.0)).rgb +
        HOOKED_tex(pos + pt * vec2( 0.0, -2.0)).rgb +
        HOOKED_tex(pos + pt * vec2( 0.0,  2.0)).rgb
    ) * 0.25;

    float luma = dot(col, vec3(0.2126, 0.7152, 0.0722));
    float midtoneMask = 4.0 * luma * (1.0 - luma); // Stronger in midtones, gentle on pure black/white
    col = clamp(col + (col - blur) * (0.28 * midtoneMask), 0.0, 1.0);

    // Skin-safe smart vibrance (boosts muted colors more than already saturated ones)
    float maxC = max(col.r, max(col.g, col.b));
    float minC = min(col.r, min(col.g, col.b));
    float sat = maxC - minC;
    float vibrance = 0.24;
    float amt = vibrance * (1.0 - sat);
    vec3 gray = vec3(dot(col, vec3(0.2126, 0.7152, 0.0722)));
    col = clamp(mix(gray, col, 1.0 + amt), 0.0, 1.0);

    return vec4(col, src.a);
}
