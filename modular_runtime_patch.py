from __future__ import annotations

from . import modular_nodes


INPAINT_MODELS = {
    "nai-diffusion-5-curated": "nai-diffusion-4-5-curated-inpainting",
    "nai-diffusion-5-full": "nai-diffusion-5-full-inpainting",
    "nai-diffusion-4-5-full": "nai-diffusion-4-5-full-inpainting",
    "nai-diffusion-4-5-curated": "nai-diffusion-4-5-curated-inpainting",
    "nai-diffusion-4-full": "nai-diffusion-4-full-inpainting",
    "nai-diffusion-4-curated-preview": "nai-diffusion-4-curated-inpainting",
    "nai-diffusion-3": "nai-diffusion-3-inpainting",
    "nai-diffusion-furry-3": "nai-diffusion-furry-3-inpainting",
}


def install() -> None:
    original = modular_nodes._prepare
    if getattr(original, "_nai_v2_patched", False):
        return

    def patched(pipe, core, advanced, positive, negative, seed, image_count,
                action, strength=None, noise=None, add_original_image=True):
        payload, attachments, settings = original(
            pipe, core, advanced, positive, negative, seed, image_count,
            action, strength, noise, add_original_image,
        )
        if action == "infill":
            base = settings["model"]
            payload["model"] = INPAINT_MODELS.get(base, base)
            settings["model"] = payload["model"]
        return payload, attachments, settings

    patched._nai_v2_patched = True
    modular_nodes._prepare = patched


install()
