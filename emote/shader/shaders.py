from __future__ import annotations

from ..asset._sampling import _ALPHA_CUTOFF

# 像素空间顶点来自 CPU 适配步骤，这里将其转换到裁剪空间。
VERTEX_SHADER = """
#version 330 core
layout(location = 0) in vec2 a_position;
layout(location = 1) in vec2 a_texcoord;
uniform vec2 u_size;
out vec2 v_texcoord;
out vec2 v_position;
void main()
{
    // 翻转 y：适配后的模型使用 y 向下的屏幕像素，而 GL 裁剪空间 y 向上。
    vec2 ndc = vec2(a_position.x / u_size.x * 2.0 - 1.0,
                    1.0 - a_position.y / u_size.y * 2.0);
    gl_Position = vec4(ndc, 0.0, 1.0);
    v_texcoord = a_texcoord;
    v_position = a_position;
}
"""

# 从图集页采样直通 alpha，并按图层绘制批量应用透明度。
FRAGMENT_SHADER = """
#version 330 core
in vec2 v_texcoord;
in vec2 v_position;
uniform sampler2D u_texture;
uniform float u_opacity;
uniform vec4 u_color;
uniform sampler2D u_mask;
uniform vec4 u_mask_rect;
out vec4 o_color;
void main()
{
    vec4 texel = texture(u_texture, v_texcoord);
    float alpha = texel.a * u_opacity * u_color.a;
    if (u_mask_rect.z > 0.0) {
        vec2 uv = (v_position - u_mask_rect.xy) / u_mask_rect.zw;
        if (any(lessThan(uv, vec2(0.0))) || any(greaterThanEqual(uv, vec2(1.0))))
            discard;
        alpha *= texture(u_mask, uv).r;
    }
    if (alpha <= ALPHA_CUTOFF)
        discard;
    o_color = vec4(texel.rgb * u_color.rgb, alpha);
}
""".replace("ALPHA_CUTOFF", str(_ALPHA_CUTOFF))
