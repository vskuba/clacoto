"""Face finishing: the unsharp loop must stop before it overshoots the source sharpness."""
import cv2
import numpy as np

import clacoto_tools.ai_.ai_enhance as enhance
import clacoto_tools.ai_.ai_face as ai_face
import clacoto_tools.ai_.ai_look as ai_look


def test_unsharp_loop_does_not_overshoot_source_sharpness(tmp_path, monkeypatch):
    """A patch below the source target is sharpened, but never past the target."""
    monkeypatch.setattr(ai_face, 'ai_face_paste', lambda *args, **kwargs: None)
    monkeypatch.setattr(ai_look, 'ai_look_probe', lambda *args, **kwargs: None)
    monkeypatch.setattr(ai_look, 'ai_look_fit', lambda *args, **kwargs: None)

    yy, xx = np.indices((80, 80))
    checker = ((((xx // 2) + (yy // 2)) % 2) * 255).astype(np.uint8)
    source = np.repeat(checker[:, :, None], 3, axis=2)
    noise = np.random.default_rng(1).integers(0, 256, (80, 80), dtype=np.uint8)
    patch = np.repeat(noise[:, :, None], 3, axis=2)
    src = tmp_path / 'source.png'
    pat = tmp_path / 'patch.png'
    cv2.imwrite(str(src), source)
    cv2.imwrite(str(pat), patch)

    got = enhance.ai_enhance_face(src, tmp_path / 'out.png', patch=pat,
                                  box=[0, 0, 80, 80], kps=[(40, 40)])

    assert got['sharp_after'] <= got['want']
