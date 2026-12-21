import pytest

LOGIN = {"email": "anna@example.org", "password": "Example123"}
REGISTER = {**LOGIN, "name": "Анна", "organization_name": "Кафе"}


@pytest.fixture
def signed_in(api):
    assert api.post("/auth/register", json=REGISTER).status_code == 201
    assert api.post("/auth/login", json=LOGIN).status_code == 200
    return api


def test_settings_are_private(api):
    assert api.get("/settings").status_code == 401
    assert api.patch("/settings", json={"profile": {"name": "Имя"}}).status_code == 401


def test_settings_persist_and_are_scoped(signed_in):
    api = signed_in
    assert api.get("/settings").json() == {
        "profile": {"email": LOGIN["email"], "name": "Анна"},
        "organization": {"name": "Кафе", "industry": None},
    }
    changes = {
        "profile": {"name": "  Мария "},
        "organization": {"name": " Зерно ", "industry": "  Общепит "},
    }
    expected = {
        "profile": {"name": "Мария", "email": LOGIN["email"]},
        "organization": {"name": "Зерно", "industry": "Общепит"},
    }
    assert api.patch("/settings", json=changes).json() == expected
    assert api.get("/auth/me").json()["name"] == "Мария"
    assert api.post("/auth/logout").status_code == 204
    assert api.get("/settings").status_code == 401

    other = LOGIN | {"email": "other@example.org"}
    assert api.post("/auth/register", json=REGISTER | other).status_code == 201
    assert api.post("/auth/login", json=other).status_code == 200
    assert api.get("/settings").json()["organization"]["name"] == "Кафе"
    assert api.patch("/settings", json={"organization": {"name": "Клиника"}}).status_code == 200
    assert api.post("/auth/login", json=LOGIN).status_code == 200
    assert api.get("/settings").json() == expected


@pytest.mark.parametrize("empty", [None, "  "])
def test_partial_update_and_clear_industry(signed_in, empty):
    def patch(fields):
        return signed_in.patch("/settings", json={"organization": fields}).json()["organization"]

    assert patch({"industry": "Еда"})["name"] == "Кафе"
    assert patch({"name": "Сеть"})["industry"] == "Еда"
    assert patch({"industry": empty}) == {"name": "Сеть", "industry": None}


@pytest.mark.parametrize(
    "changes, field",
    [
        ({"profile": {"name": " "}}, "profile.name"),
        ({"profile": {"name": "x" * 121}}, "profile.name"),
        ({"profile": {"name": "Имя", "email": "new@example.org"}}, "profile.email"),
        ({"organization": {"name": None}}, "organization.name"),
        ({"organization": {"name": " "}, "profile": {"name": "Другое"}}, "organization.name"),
        ({"organization": {"industry": "x" * 121}}, "organization.industry"),
        ({"organization": {"industry": 42}}, "organization.industry"),
        ({"organization_id": "foreign"}, "organization_id"),
        ({"profile": {"name": "Имя", "id": "foreign"}}, "profile.id"),
    ],
)
def test_invalid_patch_is_atomic(signed_in, changes, field):
    before = signed_in.get("/settings").json()
    response = signed_in.patch("/settings", json=changes)
    assert response.status_code == 422
    assert response.json()["error"]["details"]["fields"][0]["field"] == field
    assert signed_in.get("/settings").json() == before
