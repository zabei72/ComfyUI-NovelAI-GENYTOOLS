from __future__ import annotations

from . import modular_extra, modular_nodes


def install() -> None:
    original = modular_nodes._prepare
    if getattr(original, "_nai_decrisper_patched", False):
        return

    def patched(pipe, core, advanced, positive, negative, seed, image_count,
                action, strength=None, noise=None, add_original_image=True):
        payload, attachments, settings = original(
            pipe, core, advanced, positive, negative, seed, image_count,
            action, strength, noise, add_original_image,
        )
        parameters = payload["parameters"]
        parameters.pop("decrisper", None)
        if advanced.get("decrisper"):
            parameters["dynamic_thresholding"] = True
        return payload, attachments, settings

    patched._nai_decrisper_patched = True
    modular_nodes._prepare = patched
    modular_extra._prepare = patched


install()
