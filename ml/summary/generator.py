"""Сжатие нескольких близких фрагментов в один тезис на CPU."""

from functools import lru_cache
from threading import Lock

MODEL_ID = "d0rj/rut5-base-summ"
REVISION = "6e4766413c5d85bef0f4824a74580235f2950897"
VERSION = f"{MODEL_ID}@{REVISION[:8]}"
_lock = Lock()


@lru_cache(maxsize=1)
def _load():
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, revision=REVISION)
    model = AutoModelForSeq2SeqLM.from_pretrained(
        MODEL_ID, revision=REVISION, use_safetensors=True
    ).eval()
    return tokenizer, model


def generate(texts: list[str]) -> list[str]:
    """Один вход на тему, в каждой пачке до шести тем. ID в модель не попадают."""
    import torch

    with _lock, torch.inference_mode():
        tokenizer, model = _load()
        tokens = tokenizer(
            texts, padding=True, truncation=True, max_length=512, return_tensors="pt"
        )
        output = model.generate(
            input_ids=tokens["input_ids"],
            attention_mask=tokens["attention_mask"],
            do_sample=False,
            num_beams=1,
            max_new_tokens=48,
            no_repeat_ngram_size=3,
        )
        return tokenizer.batch_decode(output, skip_special_tokens=True)
