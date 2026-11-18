# -*- coding: utf-8 -*-
"""Compatibility shim: site wizard/editor live in ``editor``."""

from .editor import (
    SiteEditor,
    SiteWizard,
    append_site_to_yaml,
    build_list_site,
    fields_from_yaml,
    fields_to_yaml,
    form_values_from_site,
    load_yaml_doc,
    site_dict_from_form,
    upsert_site,
    validate_site_dict,
    write_yaml_doc,
)

__all__ = [
    "SiteEditor",
    "SiteWizard",
    "append_site_to_yaml",
    "build_list_site",
    "fields_from_yaml",
    "fields_to_yaml",
    "form_values_from_site",
    "load_yaml_doc",
    "site_dict_from_form",
    "upsert_site",
    "validate_site_dict",
    "write_yaml_doc",
]
