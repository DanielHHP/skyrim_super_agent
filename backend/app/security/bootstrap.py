from __future__ import annotations

import argparse
import getpass
import json

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.security.service import AuthService


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create the first tenant administrator without a default password."
    )
    parser.add_argument("--company-slug", required=True)
    parser.add_argument("--company-name", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name", default="")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the password from stdin instead of an interactive prompt.",
    )
    args = parser.parse_args()
    password = (
        input()
        if args.password_stdin
        else getpass.getpass("Administrator password: ")
    )
    service = AuthService(
        settings=get_settings(), session_factory=get_session_factory()
    )
    result = service.bootstrap(
        company_slug=args.company_slug,
        company_name=args.company_name,
        username=args.username,
        display_name=args.display_name,
        password=password.rstrip("\r\n"),
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
