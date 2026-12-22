def test_descriptor_details_and_bilingual_notes(web_app, monkeypatch):
    from application.modules import sparql

    monkeypatch.setitem(web_app.config, "DESC_NOTES", ["note"])
    ns = web_app.config["SOURCE_NS"]
    rows = [
        {
            "p": {"type": "literal", "value": "preferredConcept"},
            "o": {"value": ns + "M1"},
            "tlabel": {"value": "Target"},
            "cas": {"value": "a"},
            "rn": {"value": "b"},
            "rrn": {"value": "x~y"},
        }
    ]
    for lang in ("cs", "en"):
        rows.append(
            {
                "p": {"type": "literal", "value": "note"},
                "o": {"value": lang, "xml:lang": lang},
            }
        )
    with web_app.app_context():
        result = sparql.parseDescriptor({"results": {"bindings": rows}})
    assert result["labels"] == {"target": "Target", "prefCui": "M1"}
    assert result["notes"] == {"note": {"note": "en", "tnote": "cs"}}
    assert result["details"] == [
        {"p": "CAS N1", "val": "a"},
        {"p": "RN", "val": "b"},
        {"p": "RN Related", "val": "x<br>y"},
    ]


def test_concept_first_row_and_term_order(web_app):
    from application.modules import sparql

    ns = web_app.config["SOURCE_NS"]
    rows = []
    for cui, term, lang in [
        ("M2", "T1", "cs"),
        ("M1", "T2", "en"),
        ("M2", "T3", "en"),
        ("M2", "T4", "cs"),
    ]:
        rows.append(
            {
                "c": {"value": ns + cui},
                "status": {"value": "active"},
                "ctype": {"value": "concept"},
                "label": {"value": cui, "xml:lang": "en"},
                "sourceNote": {"value": term},
                "cnote": {"value": "translation"},
                "t": {"value": ns + term},
                "ttype": {"value": "NT"},
                "tlabel": {"value": term, "xml:lang": lang},
            }
        )
    with web_app.app_context():
        result = sparql.parseConcept({"results": {"bindings": rows}})
        assert sparql.parseConcept(None) == {"con_list": [], "concepts": {}}
    assert result["con_list"] == ["M2", "M1"]
    concept = result["concepts"]["M2"]
    assert concept["sourceNote"] == "T1"
    assert concept["tnote"] == "translation"
    assert concept["active"] == "true"
    terms = concept["terms"]
    assert [t["tui"] for t in terms["target"]] == ["T1", "T4"]
    assert [t["tui"] for t in terms["en"]] == ["T3"]
    assert terms["en"][0]["ttype"] == "N"
