#!/usr/bin/env python3
"""Tests for check-app-version.py. Run from the repo root:  python3 scripts/test-check-app-version.py"""

import importlib.util
import unittest

spec = importlib.util.spec_from_file_location("check_app_version", "scripts/check-app-version.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

TWO_FROMS = """\
ARG SCOUTNET_PROVIDER_VERSION="1.0.2"
FROM maven:3.9.16-eclipse-temurin-21 AS maven
FROM quay.io/keycloak/keycloak:26.8.4 AS builder
FROM quay.io/keycloak/keycloak:26.8.4
"""


class KeycloakVersion(unittest.TestCase):
    def test_from_lines(self):
        self.assertEqual(check.keycloak_version(TWO_FROMS), "26.8.4")

    def test_old_arg_style(self):
        self.assertEqual(check.keycloak_version('ARG KEYCLOAK_TAG="26.8.2"\nFROM quay.io/keycloak/keycloak:${KEYCLOAK_TAG}\n'), "26.8.2")

    def test_two_versions_are_rejected(self):
        with self.assertRaises(ValueError):
            check.keycloak_version(TWO_FROMS.replace("26.8.4 AS", "26.8.3 AS"))

    def test_other_images_do_not_count(self):
        with self.assertRaises(ValueError):
            check.keycloak_version("FROM maven:3.9.16-eclipse-temurin-21\n")


if __name__ == "__main__":
    unittest.main()
