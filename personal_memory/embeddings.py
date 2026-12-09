"""Optional local multilingual E5 inference."""
from pathlib import Path


class LocalE5:
    def __init__(self, directory):
        import numpy
        import onnxruntime
        from tokenizers import Tokenizer

        directory = Path(directory)
        self.np = numpy
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = onnxruntime.InferenceSession(
            str(directory / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.input_names = {entry.name for entry in self.session.get_inputs()}

    def encode(self, texts):
        np = self.np
        tokens = self.tokenizer.encode_batch(texts)
        mask = np.asarray([token.attention_mask for token in tokens], dtype=np.int64)
        available = {
            "input_ids": np.asarray([token.ids for token in tokens], dtype=np.int64),
            "attention_mask": mask,
            "token_type_ids": np.asarray([token.type_ids for token in tokens], dtype=np.int64),
        }
        hidden = self.session.run(None, {name: available[name] for name in self.input_names})[0]
        pooled = (hidden * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        return pooled / np.linalg.norm(pooled, axis=1, keepdims=True)

    def __call__(self, query, passages):
        query_vector = self.encode(["query: " + query])[0]
        scores = []
        for offset in range(0, len(passages), 16):
            batch = ["passage: " + text for text in passages[offset:offset + 16]]
            scores.extend((self.encode(batch) @ query_vector).tolist())
        return scores
