"""Compact, bilingual labels for equivalent tasks with distinct algorithms."""

from imagen_cli.i18n import t

_METHODS = {
    "rl_deblur": ("去模糊 | 反卷积", "Deblur | Richardson-Lucy"),
    "soft_shadow": ("亮度 | 阴影补偿", "Light | Shadow lift"),
    "alpha_decontaminate": ("去溢色 | 双边", "Defringe | Bilateral"),
    "color_regions": ("色块 | 均值漂移", "Regions | Mean shift"),
    "de_ai_bloom": ("柔光 | 高光扩散", "Glow | Bloom"),
    "diffuse_glow": ("柔光 | 漫射", "Glow | Diffuse"),
    "filmic_tone": ("色调 | 胶片", "Tone | Film"),
    "aces_tonemap": ("色调 | ACES", "Tone | ACES"),
    "guided_filter": ("细节 | 引导", "Detail | Guided"),
    "saturation": ("饱和度 | 倍率", "Saturation | Gain"),
    "vibrance": ("饱和度 | 自然", "Saturation | Vibrance"),
    "guided_smooth": ("平滑 | 引导", "Smooth | Guided"),
    "weighted_guided_smooth": ("平滑 | 加权引导", "Smooth | Weighted guide"),
    "fast_guided_smooth": ("平滑 | 快速引导", "Smooth | Fast guide"),
    "rolling_guidance": ("平滑 | 迭代引导", "Smooth | Rolling guide"),
    "l0_smooth": ("平滑 | 稀疏梯度", "Smooth | L0"),
    "wls_smooth": ("平滑 | 加权最小二乘", "Smooth | WLS"),
    "rtv_smooth": ("平滑 | 纹理分离", "Smooth | RTV approx."),
    "domain_transform": ("平滑 | 域变换", "Smooth | Domain transform"),
    "surface_blur": ("平滑 | 表面模糊", "Smooth | Surface blur"),
    "side_window": ("平滑 | 侧窗", "Smooth | Side window"),
    "kuwahara": ("平滑 | 桑原", "Smooth | Kuwahara"),
    "kuwahara_anisotropic": ("平滑 | 定向桑原", "Smooth | Directional Kuwahara"),
    "weighted_median": ("降噪 | 加权中值", "Denoise | Weighted median"),
    "chroma_denoise": ("降噪 | 色度中值", "Denoise | Chroma median"),
    "periodic_notch": ("去条纹 | 手动陷波", "Destripe | Manual notch"),
    "periodic_notch_auto": ("去条纹 | 自动陷波", "Destripe | Auto notch"),
    "brightness": ("亮度 | 倍率", "Light | Gain"),
    "light_curve": ("亮度 | 迭代曲线", "Light | Iterative curve"),
    "illumination_correct": ("亮度 | 光照校正", "Light | Illumination"),
    "sharpen": ("锐化 | 反遮罩", "Sharpen | Unsharp mask"),
    "bounded_sharpen": ("锐化 | 限幅", "Sharpen | Bounded"),
    "local_laplacian_sampled": ("细节 | 局部拉普拉斯", "Detail | Local Laplacian"),
    "multiscale_detail": ("细节 | 多尺度", "Detail | Multiscale"),
    "wls_detail": ("细节 | 加权最小二乘", "Detail | WLS"),
    "flow_line": ("线稿 | 流线", "Lines | Flow"),
    "lineart_extract": ("线稿 | 高斯差分", "Lines | XDoG"),
    "anime_line_enhance": ("线稿 | 描线", "Lines | Inking"),
}

_SHORT = {
    "superres": ("超分与修复", "Upscale / restore"),
    "matte": ("抠图", "Matting"),
    "film_grain": ("颗粒", "Grain"),
    "chromatic_aberration": ("色差", "Fringing"),
    "anti_checkerboard": ("去网格", "Degrid"),
    "subsurface_scattering": ("肤色柔化", "Skin soften"),
    "de_haloing": ("去光晕", "Dehalo"),
    "focus_lines": ("集中线", "Focus lines"),
    "screentone": ("网点", "Screentone"),
    "sticker_outline": ("贴纸描边", "Outline"),
    "vignette": ("暗角", "Vignette"),
    "color_temperature": ("色温", "Temperature"),
    "cel_shade": ("平涂", "Cel shade"),
    "pixelate": ("像素化", "Pixelate"),
    "anamorphic_flare": ("横向眩光", "Lens flare"),
    "color_transfer": ("色彩迁移", "Color transfer"),
    "line_color": ("线稿染色", "Line tint"),
    "color_balance": ("色彩平衡", "Color balance"),
    "fisheye": ("鱼眼", "Fisheye"),
    "color_purity": ("净色", "Color cleanup"),
    "edge_antialias": ("抗锯齿", "Antialias"),
    "linear_resize": ("线性缩放", "Linear resize"),
}


def method_label(op: str, fallback: str) -> str:
    names = _METHODS.get(op) or _SHORT.get(op)
    if not names:
        return fallback
    chinese, english = names
    return t(english, chinese)


def resolve_method(label: str) -> str | None:
    for op, labels in _METHODS.items():
        if label.casefold() in (value.casefold() for value in labels):
            return op
    return None
