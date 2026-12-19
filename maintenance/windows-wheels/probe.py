"""Offline release checks. Run via matrix.py, which provides the wheel and scratch space."""

import asyncio
import datetime
import gc
import platform
import sqlite3
import sys
from contextlib import closing
from importlib.metadata import version
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise AssertionError(f"Unexpected network operation: {event}")


WSDL_URL = "https://example.invalid/double.wsdl"
SERVICE = "https://example.invalid/double"
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
WSDL = b"""<definitions xmlns="http://schemas.xmlsoap.org/wsdl/"
    xmlns:s="http://schemas.xmlsoap.org/wsdl/soap/" xmlns:t="urn:double"
    xmlns:x="http://www.w3.org/2001/XMLSchema" targetNamespace="urn:double">
  <types><x:schema targetNamespace="urn:double">
    <x:element name="Double" type="x:int"/>
    <x:element name="Answer" type="x:int"/>
  </x:schema></types>
  <message name="Request"><part name="value" element="t:Double"/></message>
  <message name="Result"><part name="value" element="t:Answer"/></message>
  <portType name="Math"><operation name="Double">
    <input message="t:Request"/><output message="t:Result"/>
  </operation></portType>
  <binding name="Binding" type="t:Math">
    <s:binding transport="http://schemas.xmlsoap.org/soap/http" style="document"/>
    <operation name="Double"><s:operation soapAction="urn:double"/>
      <input><s:body use="literal"/></input>
      <output><s:body use="literal"/></output>
    </operation>
  </binding>
  <service name="Math"><port name="Port" binding="t:Binding">
    <s:address location="https://example.invalid/double"/>
  </port></service>
</definitions>"""
RESPONSE = f"""<s:Envelope xmlns:s="{SOAP}" xmlns:t="urn:double">
    <s:Body><t:Answer>42</t:Answer></s:Body></s:Envelope>""".encode()


def seed(cache):
    # Only the clock is controlled. Zeep and SQLite write both rows themselves.
    class Clock:
        @staticmethod
        def now(tz):
            return datetime.datetime.now(tz).replace(second=0, microsecond=micros)

    clock = SimpleNamespace(datetime=Clock, timezone=datetime.timezone)
    with patch("zeep.cache.datetime", clock):
        for micros, url in ((123456, WSDL_URL), (0, WSDL_URL + "?whole")):
            cache.add(url, WSDL)
    with closing(sqlite3.connect("upgrade.db")) as db:
        rows = dict(db.execute("SELECT url, created FROM request"))
    assert rows[WSDL_URL].endswith(":00.123456+00:00")
    assert rows[WSDL_URL + "?whole"].endswith(":00+00:00")
    print("PASS 4.3.3 wrote both SQLite rows")


def soap_reply(request, body):
    assert request.method == "POST" and str(request.url) == SERVICE
    assert request.headers["SOAPAction"] == '"urn:double"'
    root = ElementTree.fromstring(body)
    assert root.tag == f"{{{SOAP}}}Envelope"
    assert root.findtext(f"{{{SOAP}}}Body/{{urn:double}}Double") == "21"
    return RESPONSE


def check_base(cache):
    import requests
    from zeep import Client
    from zeep.transports import AsyncTransport, Transport

    assert find_spec("httpx") is None
    assert cache.get(WSDL_URL) == WSDL
    with requests.Session() as session:
        session.trust_env = False
        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = "text/xml"
        with patch.object(session, "send") as send:
            client = Client(WSDL_URL, transport=Transport(cache=cache, session=session))
            send.assert_not_called()

            # Validate the serialized request before returning the SOAP reply.
            def reply(request, **kwargs):
                response._content = soap_reply(request, request.body)
                return response

            send.side_effect = reply
            answer = client.service.Double(21)
            assert type(answer) is int and answer == 42
            send.assert_called_once()
    print("PASS fractional cache hit, sync SOAP request and typed reply")
    failed = False
    try:
        assert cache.get(WSDL_URL + "?whole") == WSDL
    except ValueError as error:
        if "invalid literal for int() with base 10: b'00+00'" not in str(error):
            raise
        print("XFAIL #1507 whole-second UTC cache read:", error)
        failed = True
    else:
        print("PASS whole-second UTC cache hit")

    cleanup = []
    with patch.object(sys, "unraisablehook", lambda e: cleanup.append(e.exc_value)):
        try:
            AsyncTransport()
        except RuntimeError as error:
            assert "pip install zeep[async]" in str(error)
        else:
            raise AssertionError("Missing async extra did not raise RuntimeError")
        gc.collect()
    print("PASS missing async extra produced the documented installation hint")
    if cleanup:
        assert len(cleanup) == 1 and isinstance(cleanup[0], AttributeError)
        assert (
            str(cleanup[0])
            == "'AsyncTransport' object has no attribute '_close_session'"
        )
        print("XFAIL #1515 extra cleanup error:", cleanup[0])
        failed = True
    else:
        print("PASS no extra cleanup error")
    return failed


async def check_async(cache):
    import httpx
    from zeep import AsyncClient
    from zeep.transports import AsyncTransport

    calls = []

    def reply(request):
        calls.append(request.method)
        return httpx.Response(
            200,
            content=soap_reply(request, request.content),
            headers={"Content-Type": "text/xml"},
        )

    with httpx.Client(transport=httpx.MockTransport(reply), trust_env=False) as sync:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(reply), trust_env=False
        ) as http:
            transport = AsyncTransport(client=http, wsdl_client=sync, cache=cache)
            client = AsyncClient(WSDL_URL, transport=transport)
            answer = await client.service.Double(21)
            assert type(answer) is int and answer == 42
            assert calls == ["POST"]
    print("PASS async SOAP request and typed reply, HTTPX", version("httpx"))


def main():
    phase, minor = sys.argv[1:]
    # Windows may use a local socket pair to build the event loop. Install
    # the network guard after loop setup and before any Zeep imports or calls.
    with asyncio.Runner() as runner:
        sys.addaudithook(offline)
        run_phase(phase, minor, runner)


def run_phase(phase, minor, runner):
    from zeep.cache import SqliteCache

    assert (
        sys.implementation.name == "cpython"
        and platform.python_version().startswith(minor + ".")
    )
    assert version("zeep") == ("4.3.3" if phase == "seed" else "5.0.0")
    print(
        "CPython",
        platform.python_version(),
        "Zeep",
        version("zeep"),
        "lxml",
        version("lxml"),
        "requests",
        version("requests"),
        "SQLite",
        sqlite3.sqlite_version,
    )
    cache = SqliteCache(path="upgrade.db")
    if phase == "seed":
        seed(cache)
    elif phase == "base":
        if check_base(cache):
            sys.exit(10)
    elif phase == "async":
        runner.run(check_async(cache))
    else:
        raise ValueError(phase)


if __name__ == "__main__":
    main()
