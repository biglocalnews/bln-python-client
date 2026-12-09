"""Offline tests for error reporting in the upload path (see warn-scraper #805).

These tests mock the HTTP layer, so they need no API token or network access.
"""

from unittest import mock

import pytest

from bln import client
from bln.exceptions import APIException


def _response(status_code, payload=None):
    """Build a fake requests.Response with a status code and a JSON body."""
    res = mock.Mock()
    res.status_code = status_code
    res.json.return_value = payload
    return res


def _upload_uri_payload(ok=None, err=None):
    """Build the GraphQL body that createFileUploadUri returns."""
    return {"data": {"createFileUploadUri": {"ok": ok, "err": err}}}


def test_get_upload_uri_reports_http_status():
    """A 503 from the API is reported instead of 'No data returned'."""
    with mock.patch.object(client.requests, "post", return_value=_response(503)):
        uri, err = client._get_upload_uri("https://x/graphql", "t", "p", "a.csv")
    assert uri is None
    assert "Service Unavailable" in err
    assert "No data returned" not in err


def test_get_upload_uri_reports_graphql_errors():
    """Report GraphQL 'errors' when the mutation returns no data."""
    body = {"data": None, "errors": [{"message": "Project not found"}]}
    with mock.patch.object(client.requests, "post", return_value=_response(200, body)):
        uri, err = client._get_upload_uri("https://x/graphql", "t", "p", "a.csv")
    assert uri is None
    assert "Project not found" in err


def test_get_upload_uri_handles_null_mutation_result():
    """A null createFileUploadUri result does not raise a TypeError."""
    body = {"data": {"createFileUploadUri": None}}
    with mock.patch.object(client.requests, "post", return_value=_response(200, body)):
        uri, err = client._get_upload_uri("https://x/graphql", "t", "p", "a.csv")
    assert uri is None
    assert err == "No data returned from _get_upload_url"


def test_get_upload_uri_reports_mutation_err():
    """The mutation's own 'err' field is passed through unchanged."""
    body = _upload_uri_payload(err="file name not allowed")
    with mock.patch.object(client.requests, "post", return_value=_response(200, body)):
        uri, err = client._get_upload_uri("https://x/graphql", "t", "p", "a.csv")
    assert uri is None
    assert err == "file name not allowed"


def test_get_upload_uri_success():
    """A good response returns the upload URI and no error."""
    ok = {"name": "a.csv", "uri": "https://storage.example/a", "uriType": "GCS"}
    body = _upload_uri_payload(ok=ok)
    with mock.patch.object(client.requests, "post", return_value=_response(200, body)):
        uri, err = client._get_upload_uri("https://x/graphql", "t", "p", "a.csv")
    assert err is None
    assert uri == ok


def test_upload_file_retries_and_surfaces_503(tmp_path):
    """_upload_file retries a 503 and raises with the real status, not a generic one."""
    path = tmp_path / "pa.csv"
    path.write_text("a,b\n1,2\n")
    with (
        mock.patch.object(client.requests, "post", return_value=_response(503)) as post,
        mock.patch("retry.api.time.sleep") as sleep,
    ):
        with pytest.raises(APIException, match="Service Unavailable"):
            client._upload_file("https://x/graphql", "t", "p", str(path))
    # the existing @retry(tries=4) decorator already retries the call
    assert post.call_count == 4
    assert sleep.call_count == 3


def test_get_upload_uri_reports_nonstandard_status():
    """A status code missing from http.client.responses does not raise KeyError."""
    with mock.patch.object(client.requests, "post", return_value=_response(520)):
        uri, err = client._get_upload_uri("https://x/graphql", "t", "p", "a.csv")
    assert uri is None
    assert "HTTP 520" in err
