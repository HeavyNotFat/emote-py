from __future__ import annotations

# 像素空间顶点来自 CPU 适配步骤，这里将其转换到裁剪空间。
VERTEX_SHADER = """
#version 330 core
layout(location = 0) in vec2 a_position;
layout(location = 1) in vec2 a_texcoord;
uniform vec2 u_size;
out vec2 v_texcoord;
void main()
{
    // 翻转 y：适配后的模型使用 y 向下的屏幕像素，而 GL 裁剪空间 y 向上。
    vec2 ndc = vec2(a_position.x / u_size.x * 2.0 - 1.0,
                    1.0 - a_position.y / u_size.y * 2.0);
    gl_Position = vec4(ndc, 0.0, 1.0);
    v_texcoord = a_texcoord;
}
"""

# 从图集页采样直通 alpha，并按图层绘制批量应用透明度。
FRAGMENT_SHADER = """
#version 330 core
in vec2 v_texcoord;
uniform sampler2D u_texture;
uniform float u_opacity;
out vec4 o_color;
void main()
{
    vec4 texel = texture(u_texture, v_texcoord);
    // 丢弃完全透明的纹素，减少过绘制并避免 mipmap 边缘伪影。
    if (texel.a <= 0.001)
        discard;
    // 保持 RGB 直通；GLBase 的混合状态会分别处理颜色与 alpha 因子。
    o_color = vec4(texel.rgb, texel.a * u_opacity);
}
"""
