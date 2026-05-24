from presidio_analyzer import AnalyzerEngine, EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpEngineProvider


# Presidio's default NLP engine config drops spaCy ORG entities via
# labels_to_ignore. We override the engine config so ORG survives and is
# remapped to ORGANIZATION before any recognizer runs.
_NLP_CONFIG = {
    "nlp_engine_name": "spacy",
    "models": [{"lang_code": "en", "model_name": "en_core_web_lg"}],
    "ner_model_configuration": {
        "labels_to_ignore": ["O"],
        "model_to_presidio_entity_mapping": {
            "PER": "PERSON",
            "PERSON": "PERSON",
            "LOC": "LOCATION",
            "GPE": "LOCATION",
            "ORG": "ORGANIZATION",
            "NORP": "NRP",
            "DATE": "DATE_TIME",
            "TIME": "DATE_TIME",
        },
    },
}
_nlp_engine = NlpEngineProvider(nlp_configuration=_NLP_CONFIG).create_engine()


class OrganizationRecognizer(EntityRecognizer):
    """Surface ORGANIZATION entities from Presidio's NLP artifacts.

    The default SpacyRecognizer only emits PERSON/LOCATION/DATE_TIME/NRP;
    this fills the ORGANIZATION gap (hospitals, companies, etc.) by reading
    the artifacts already produced by the NLP engine — no second spaCy pass.
    """

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["ORGANIZATION"],
            supported_language="en",
            name="OrganizationRecognizer",
        )

    def load(self) -> None:
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        if not nlp_artifacts or "ORGANIZATION" not in entities:
            return []
        return [
            RecognizerResult(
                entity_type="ORGANIZATION",
                start=ent.start_char,
                end=ent.end_char,
                score=0.85,
            )
            for ent in nlp_artifacts.entities
            if ent.label_ == "ORGANIZATION"
        ]


_analyzer = AnalyzerEngine(nlp_engine=_nlp_engine)
_analyzer.registry.add_recognizer(OrganizationRecognizer())


def redact(text: str) -> tuple[str, dict[str, str]]:
    """
    Returns (anonymised_text, pii_map).
    pii_map: {placeholder: original} for restoration.
    Placeholders use the format <ENTITY_TYPE_N>, numbered left-to-right per type.
    """
    results = _analyzer.analyze(text=text, language="en")
    if not results:
        return text, {}

    # Number placeholders left-to-right so PERSON_1 is the first person mentioned.
    type_counters: dict[str, int] = {}
    mapping: dict[str, str] = {}
    spans: list[tuple[int, int, str]] = []
    for r in sorted(results, key=lambda x: x.start):
        type_counters[r.entity_type] = type_counters.get(r.entity_type, 0) + 1
        placeholder = f"<{r.entity_type}_{type_counters[r.entity_type]}>"
        mapping[placeholder] = text[r.start:r.end]
        spans.append((r.start, r.end, placeholder))

    # Apply replacements right-to-left so earlier offsets stay valid.
    # (Bypassing AnonymizerEngine because its operators dict is keyed by entity
    # type, which collapses multiple instances of the same type to one placeholder.)
    anonymised = text
    for start, end, placeholder in sorted(spans, key=lambda x: x[0], reverse=True):
        anonymised = anonymised[:start] + placeholder + anonymised[end:]
    return anonymised, mapping


def restore(chunk: str, pii_map: dict[str, str]) -> str:
    """Replace placeholders with original PII. No-op if placeholder absent in chunk."""
    if not pii_map:
        return chunk
    for placeholder, original in pii_map.items():
        chunk = chunk.replace(placeholder, original)
    return chunk
