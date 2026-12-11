//!HOOK MAIN
//!BIND HOOKED
//!DESC Twitcho - AMD FidelityFX Contrast Adaptive Sharpening (CAS)

vec4 hook() {
    vec2 pos = HOOKED_pos;
    vec2 pt  = HOOKED_pt;

    vec4 center = HOOKED_tex(pos);
    vec3 c = center.rgb;
    vec3 n = HOOKED_tex(pos + pt * vec2( 0.0, -1.0)).rgb;
    vec3 s = HOOKED_tex(pos + pt * vec2( 0.0,  1.0)).rgb;
    vec3 w = HOOKED_tex(pos + pt * vec2(-1.0,  0.0)).rgb;
    vec3 e = HOOKED_tex(pos + pt * vec2( 1.0,  0.0)).rgb;

    vec3 nw = HOOKED_tex(pos + pt * vec2(-1.0, -1.0)).rgb;
    vec3 ne = HOOKED_tex(pos + pt * vec2( 1.0, -1.0)).rgb;
    vec3 sw = HOOKED_tex(pos + pt * vec2(-1.0,  1.0)).rgb;
    vec3 se = HOOKED_tex(pos + pt * vec2( 1.0,  1.0)).rgb;

    // Soft min and max (blending 5-tap cross with 9-tap box for artifact-free edges)
    vec3 mnRGB  = min(min(min(n, e), min(s, w)), c);
    vec3 mnRGB2 = min(mnRGB, min(min(nw, ne), min(sw, se)));
    mnRGB += mnRGB2;

    vec3 mxRGB  = max(max(max(n, e), max(s, w)), c);
    vec3 mxRGB2 = max(mxRGB, max(max(nw, ne), max(sw, se)));
    mxRGB += mxRGB2;

    vec3 rcpMxRGB = 1.0 / max(mxRGB, vec3(0.0001));
    vec3 ampRGB = clamp(min(mnRGB, 2.0 - mxRGB) * rcpMxRGB, 0.0, 1.0);
    ampRGB = sqrt(ampRGB);

    // Tuned sharpness for 1080p/1440p Twitch live streams (0.70)
    float sharpness = 0.70;
    float peak = -1.0 / mix(8.0, 5.0, sharpness);

    vec3 weightRGB = ampRGB * peak;
    vec3 rcpWeightRGB = 1.0 / (1.0 + 4.0 * weightRGB);

    vec3 window = n + s + w + e;
    vec3 outColor = clamp((window * weightRGB + c) * rcpWeightRGB, 0.0, 1.0);
    return vec4(outColor, center.a);
}
