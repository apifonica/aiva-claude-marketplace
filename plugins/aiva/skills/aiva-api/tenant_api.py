#!/usr/bin/env python3
"""AIVA Tenant API client: python3 tenant_api.py -h. Library: tenant_api.Client(profile)."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import openapi_client


def Client(profile=None, work=None):
    return openapi_client.Client("t", profile, work)


if __name__ == "__main__":
    openapi_client.cli("t")
