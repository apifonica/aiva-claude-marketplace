#!/usr/bin/env python3
"""AIVA Account API client: python3 account_api.py -h. Library: account_api.Client(profile)."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import openapi_client


def Client(profile=None, work=None):
    return openapi_client.Client("a", profile, work)


if __name__ == "__main__":
    openapi_client.cli("a")
