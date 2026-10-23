"""Regression tests for cotcher.

A package marker is required here: ``unittest`` discovery only recurses into
directories that are importable packages, and the tests import the top-level
``config`` / ``matcher`` / ``clipboard`` modules from the project root plus
``tools.build`` from the maintenance-script package.
"""
