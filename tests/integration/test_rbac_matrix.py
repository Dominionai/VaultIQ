"""The full access-control matrix, checked from the outside over HTTP.

The expected tables below are written out by hand and deliberately do NOT
import app.core.permissions. If the policy code and these tables ever
disagree, a test fails and a human has to decide which one is right.
"""

import itertools

import pytest


READABLE = {
    "employee": {"general"},
    "finance": {"general", "finance"},
    "marketing": {"general", "marketing"},
    "hr": {"general", "hr"},
    "executive": {"general", "finance", "marketing", "hr"},
}

CAN_UPLOAD = {"finance", "marketing", "hr", "executive"}

ROLES = list(READABLE)
CATEGORIES = ["general", "finance", "marketing", "hr"]

# Four unique words per category, so a question can target exactly one document.
MARKERS = {
    "general": "sunrise orchard lantern harbour",
    "finance": "granite ledger copper vault",
    "marketing": "velvet banner carousel spark",
    "hr": "willow roster tenure ribbon",
}


def document_text(category):
    return f"The {MARKERS[category]} report."


@pytest.fixture
def corpus(client, make_user):
    """One document per category, uploaded by an executive."""

    _, executive = make_user("executive")
    ids = {}

    for category in MARKERS:
        response = client.post(
            "/documents/upload",
            headers=executive,
            data={"category": category},
            files={"file": (f"{category}.txt", document_text(category).encode(), "text/plain")},
        )
        assert response.status_code == 202, response.text
        ids[category] = response.json()["id"]

    return {"ids": ids, "executive": executive}


@pytest.mark.parametrize(("role", "category"), itertools.product(ROLES, CATEGORIES))
def test_reading_a_single_document(client, make_user, corpus, role, category):
    _, headers = make_user(role)

    response = client.get(f"/documents/{corpus['ids'][category]}", headers=headers)

    assert response.status_code == (200 if category in READABLE[role] else 403)


@pytest.mark.parametrize("role", ROLES)
def test_listing_shows_exactly_the_readable_documents(client, make_user, corpus, role):
    _, headers = make_user(role)

    listed = client.get("/documents", headers=headers).json()

    assert {item["category"] for item in listed} == READABLE[role]


@pytest.mark.parametrize(("role", "category"), itertools.product(ROLES, CATEGORIES))
def test_listing_by_category(client, make_user, corpus, role, category):
    _, headers = make_user(role)

    response = client.get("/documents", params={"category": category}, headers=headers)

    assert response.status_code == (200 if category in READABLE[role] else 403)


@pytest.mark.parametrize(("role", "category"), itertools.product(ROLES, CATEGORIES))
def test_uploading(client, make_user, role, category):
    _, headers = make_user(role)

    response = client.post(
        "/documents/upload",
        headers=headers,
        data={"category": category},
        files={"file": ("new.txt", f"fresh {role} {category} content".encode(), "text/plain")},
    )

    allowed = role in CAN_UPLOAD and category in READABLE[role]
    assert response.status_code == (202 if allowed else 403)


@pytest.mark.parametrize(("role", "category"), itertools.product(ROLES, CATEGORIES))
def test_asking_the_assistant_about_each_category(
    client, make_user, corpus, fake_llm, role, category
):
    _, headers = make_user(role)

    body = client.post("/chat", headers=headers, json={"question": MARKERS[category]}).json()

    if category in READABLE[role]:
        assert body["sources"], f"{role} should find the {category} document"
        assert {s["category"] for s in body["sources"]} <= READABLE[role]
    else:
        # Nothing readable matches, and the restricted words never reach the model.
        assert body["sources"] == []
        assert document_text(category) not in fake_llm.prompt_text


@pytest.mark.parametrize("role", ROLES)
def test_a_chat_never_returns_an_unreadable_category(client, make_user, corpus, fake_llm, role):
    _, headers = make_user(role)
    everything = " ".join(MARKERS.values())

    body = client.post("/chat", headers=headers, json={"question": everything}).json()

    assert {s["category"] for s in body["sources"]} <= READABLE[role]

    # The question contains the marker words, so look for the document's own sentence.
    for category in set(CATEGORIES) - READABLE[role]:
        assert document_text(category) not in fake_llm.prompt_text


@pytest.mark.parametrize(("role", "category"), itertools.product(ROLES, CATEGORIES))
def test_managing_someone_elses_document(client, make_user, corpus, role, category):
    """Only the uploader or an executive can delete or re-index a document.

    The documents here belong to an executive, so every other role must be
    refused: with 403 if they can read it, or 404 if they cannot even see it.
    """

    if role == "executive":
        pytest.skip("executives are allowed; covered by the management tests")

    _, headers = make_user(role)
    document_id = corpus["ids"][category]
    expected = 403 if category in READABLE[role] else 404

    assert client.delete(f"/documents/{document_id}", headers=headers).status_code == expected
    assert client.post(f"/documents/{document_id}/reindex", headers=headers).status_code == expected


@pytest.mark.parametrize("category", CATEGORIES)
def test_executives_can_manage_every_category(client, make_user, corpus, category):
    _, other_executive = make_user("executive")
    document_id = corpus["ids"][category]

    assert (
        client.post(f"/documents/{document_id}/reindex", headers=other_executive).status_code == 202
    )
    assert client.delete(f"/documents/{document_id}", headers=other_executive).status_code == 204


@pytest.mark.parametrize("role", ROLES)
def test_only_executives_can_administer_users(client, make_user, role):
    _, headers = make_user(role)
    target, _ = make_user("employee")

    listing = client.get("/users", headers=headers)
    update = client.patch(f"/users/{target.id}", json={"role": "hr"}, headers=headers)

    assert listing.status_code == (200 if role == "executive" else 403)
    assert update.status_code == (200 if role == "executive" else 403)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/auth/me"),
        ("post", "/auth/logout"),
        ("get", "/documents"),
        ("get", "/documents/1"),
        ("delete", "/documents/1"),
        ("post", "/documents/1/reindex"),
        ("post", "/chat"),
        ("get", "/users"),
        ("patch", "/users/1"),
    ],
)
def test_every_protected_route_rejects_anonymous_requests(client, method, path):
    response = getattr(client, method)(path)

    assert response.status_code in (401, 403)
