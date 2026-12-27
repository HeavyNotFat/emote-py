from __future__ import annotations

# Pixel-space positions come from the CPU fitting step; translate them to clip space.
VERTEX_SHADER = """
#version 330 core
layout(location = 0) in vec2 a_position;
layout(location = 1) in vec2 a_texcoord;
uniform vec2 u_size;
out vec2 v_texcoord;
void main()
{
    // Flip y because the fitted model uses y-down screen pixels while GL clip space is y-up.
    vec2 ndc = vec2(a_position.x / u_size.x * 2.0 - 1.0,
                    1.0 - a_position.y / u_size.y * 2.0);
    gl_Position = vec4(ndc, 0.0, 1.0);
    v_texcoord = a_texcoord;
}
"""

# Sample atlas pages with straight alpha and apply opacity per layer draw.
FRAGMENT_SHADER = """
#version 330 core
in vec2 v_texcoord;
uniform sampler2D u_texture;
uniform float u_opacity;
out vec4 o_color;
void main()
{
    vec4 texel = texture(u_texture, v_texcoord);
    // Discard empty texels to cut overdraw and avoid edge artifacts from mipmapping.
    if (texel.a <= 0.001)
        discard;
    // Keep RGB straight; the blend state in GLBase separates color and alpha factors.
    o_color = vec4(texel.rgb, texel.a * u_opacity);
}
"""
