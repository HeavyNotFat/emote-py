from __future__ import annotations

from ..asset.sampling import ALPHA_CUTOFF

VERTEX_SHADER = """
#version 330 core
// 位置已经在 CPU 侧完成模型变形和视图变换，单位为视口逻辑像素。
// 这里不乘设备像素比，DPR 只用于 glViewport 的帧缓冲尺寸。
layout(location = 0) in vec2 a_position;
layout(location = 1) in vec2 a_texcoord;
uniform vec2 u_size;
out vec2 v_texcoord;
out vec2 v_position;
void main()
{
    // 逻辑像素的 (0, 0) 在左上，映射到 NDC 的 (-1, +1)。
    // 所有图层使用同一个深度，遮挡顺序已经由 CPU 排好。
    vec2 ndc = vec2(a_position.x / u_size.x * 2.0 - 1.0,
                    1.0 - a_position.y / u_size.y * 2.0);
    gl_Position = vec4(ndc, 0.0, 1.0);
    v_texcoord = a_texcoord;
    // 遮罩使用逻辑像素坐标。gl_FragCoord 则是左下原点的帧缓冲像素，不能直接代用。
    v_position = a_position;
}
"""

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
    // 图集纹理（单元 0）的 RGB 未预乘。图层和整体乘色的 alpha 只影响覆盖度。
    vec4 texel = texture(u_texture, v_texcoord);
    float alpha = texel.a * u_opacity * u_color.a;
    // rect 是逻辑像素的 (左, 上, 宽, 高)。宽为 0 表示关闭遮罩，避免除零。
    if (u_mask_rect.z > 0.0) {
        vec2 uv = (v_position - u_mask_rect.xy) / u_mask_rect.zw;
        // 矩形使用半开区间。不能只依赖纹理 clamp，否则矩形外会重复边缘 alpha。
        if (any(lessThan(uv, vec2(0.0))) || any(greaterThanEqual(uv, vec2(1.0))))
            discard;
        // 单元 1 是 R8 遮罩，上传的首行对应 v=0，与左上原点的逻辑坐标一致。
        alpha *= texture(u_mask, uv).r;
    }
    // 和 CPU 命中检测共享阈值；混合阶段才会用 alpha 乘 RGB，避免重复预乘。
    if (alpha <= ALPHA_CUTOFF)
        discard;
    o_color = vec4(texel.rgb * u_color.rgb, alpha);
}
""".replace("ALPHA_CUTOFF", str(ALPHA_CUTOFF))
