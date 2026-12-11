//!HOOK MAIN
//!BIND HOOKED
//!DESC Twitcho - Edge-Preserving Compression & Mosquito Noise Smoother

vec4 hook() {
    vec2 pos = HOOKED_pos;
    vec2 pt  = HOOKED_pt;

    vec4 center = HOOKED_tex(pos);
    vec3 c = center.rgb;

    vec3 sum = c * 2.0;
    float totalW = 2.0;

    vec2 offsets[8];
    offsets[0] = vec2(-1.0, -1.0);
    offsets[1] = vec2( 0.0, -1.0);
    offsets[2] = vec2( 1.0, -1.0);
    offsets[3] = vec2(-1.0,  0.0);
    offsets[4] = vec2( 1.0,  0.0);
    offsets[5] = vec2(-1.0,  1.0);
    offsets[6] = vec2( 0.0,  1.0);
    offsets[7] = vec2( 1.0,  1.0);

    // Bilateral-like edge-preserving filter: smooths compression blocks while keeping sharp text/UI
    for (int i = 0; i < 8; i++) {
        vec3 sampleCol = HOOKED_tex(pos + pt * offsets[i]).rgb;
        vec3 diff = sampleCol - c;
        float dist2 = dot(diff, diff);
        float w = exp(-dist2 * 95.0);
        sum += sampleCol * w;
        totalW += w;
    }

    return vec4(sum / totalW, center.a);
}
