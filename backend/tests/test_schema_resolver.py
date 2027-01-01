import pytest

from app.diff_engine import compare_specs
from app.unchecked import find_unchecked


def make_spec(schema, components=None, where="request", required=False):
    content = {"content": {"application/json": {"schema": schema}}}
    operation = (
        {"requestBody": {**content, "required": required}}
        if where == "request"
        else {"responses": {"200": content}}
    )
    return {
        "openapi": "3.0.0",
        "paths": {"/users": {"post": operation}},
        "components": {"schemas": components or {}},
    }


def obj(required=(), **properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
    }


def ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def changes(old, new):
    return [
        (item["type"], item["evidence"].get("property"))
        for item in compare_specs(old, new)
    ]


INTEGER, STRING = {"type": "integer"}, {"type": "string"}


@pytest.mark.parametrize("where", ["request", "response"])
@pytest.mark.parametrize(
    "build, name",
    [
        (lambda kind: obj(age=kind), "age"),
        (lambda kind: obj(a=obj(b=obj(age=kind))), "a.b.age"),
        (lambda kind: obj(tags={"type": "array", "items": kind}), "tags[]"),
        (lambda kind: {"type": "array", "items": obj(age=kind)}, "[].age"),
        (lambda kind: obj(map={"additionalProperties": kind}), "map{}"),
        (lambda kind: {"allOf": [obj(x=STRING), obj(age=kind)]}, "age"),
    ],
)
def test_finds_nested_type_change(where, build, name):
    expected = [
        (
            "request_body_property_type_changed"
            if where == "request"
            else "response_property_type_changed",
            name,
        )
    ]
    old, new = build(INTEGER), build(STRING)

    assert changes(
        make_spec(old, where=where), make_spec(new, where=where)
    ) == expected
    # The same change behind a $ref must give the same result.
    assert changes(
        make_spec(ref("User"), {"User": old}, where),
        make_spec(ref("User"), {"User": new}, where),
    ) == expected


def test_schema_that_refers_to_itself():
    def user(kind):
        return {"User": obj(age=kind, friend=ref("User"))}

    assert changes(
        make_spec(ref("User"), user(INTEGER)),
        make_spec(ref("User"), user(STRING)),
    ) == [("request_body_property_type_changed", "age")]


def test_change_two_references_deep():
    def parts(kind):
        return {"User": obj(home=ref("Address")), "Address": obj(code=kind)}

    assert changes(
        make_spec(ref("User"), parts(INTEGER)),
        make_spec(ref("User"), parts(STRING)),
    ) == [("request_body_property_type_changed", "home.code")]


def test_moving_a_schema_behind_ref_is_not_a_change():
    old = make_spec(obj(age=INTEGER))
    new = make_spec(ref("User"), {"User": obj(age=INTEGER)})
    assert compare_specs(old, new) == []
    assert find_unchecked(old, new, []) == []


def test_nested_field_added_removed_and_required():
    old = make_spec(obj(a=obj(x=STRING, y=STRING)))
    new = make_spec(obj(a=obj(["y", "z"], y=STRING, z=STRING)))
    assert sorted(changes(old, new)) == [
        ("request_body_property_added", "a.z"),
        ("request_body_property_became_required", "a.y"),
        ("request_body_property_removed", "a.x"),
    ]


def test_body_became_required():
    schema = obj(age=INTEGER)
    assert changes(
        make_spec(schema), make_spec(schema, required=True)
    ) == [("request_body_property_became_required", "(body)")]


def test_parameter_behind_ref():
    def spec(kind):
        return {
            "paths": {
                "/users": {
                    "parameters": [{"$ref": "#/components/parameters/Page"}],
                    "get": {},
                }
            },
            "components": {
                "parameters": {
                    "Page": {"name": "page", "in": "query", "schema": ref("P")}
                },
                "schemas": {"P": kind},
            },
        }

    found = compare_specs(spec(INTEGER), spec(STRING))
    assert [item["type"] for item in found] == ["parameter_type_changed"]


@pytest.mark.parametrize(
    "old, new",
    [
        ({"type": "string", "enum": ["a", "b"]}, {"type": "string", "enum": ["a"]}),
        ({"type": "string"}, {"type": "string", "maxLength": 5}),
        ({"oneOf": [INTEGER]}, {"oneOf": [STRING]}),
    ],
)
def test_warns_about_changes_it_does_not_explain(old, new):
    old, new = make_spec(obj(status=old)), make_spec(obj(status=new))
    warnings = find_unchecked(old, new, [])
    assert len(warnings) == 1
    assert "POST /users request status" in warnings[0]


def test_description_change_is_ignored():
    old = make_spec(obj(description={**STRING, "description": "Old"}))
    new = make_spec(obj(description={**STRING, "description": "New"}))
    assert compare_specs(old, new) == []
    assert find_unchecked(old, new, []) == []
