"""Bounded metadata requests to known package registries."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel

MAX_RESPONSE = 2 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


@dataclass
class PackageRegistry:
    id: str
    origin: str
    pattern: str
    resource: Callable[[str], str]
    parse: Callable[[bytes], dict[str, object]]

    def fetch(self, query: BaseModel) -> bytes:
        payload = query.model_dump()
        name = payload.get("name")
        if (
            not isinstance(name, str)
            or len(name) > 250
            or not re.fullmatch(self.pattern, name)
            or ".." in name
        ):
            raise ValueError("invalid public package name")
        if not self.origin.startswith("https://"):
            raise ValueError("only HTTPS registries are supported")
        request = Request(self.origin + self.resource(name), headers={"User-Agent": "RepoMonitor/2"})  # noqa: S310
        try:
            with build_opener(NoRedirect()).open(request, timeout=5) as response:
                content = response.read(MAX_RESPONSE + 1)
        except HTTPError as exc:
            if exc.code == 404:
                return b'{"latest":null}'
            raise
        if len(content) > MAX_RESPONSE:
            raise ValueError("registry response too large")
        return json.dumps(self.parse(content), sort_keys=True).encode()
