# coding: latin-1
###############################################################################
# Copyright (c) 2023 European Commission
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
###############################################################################
"""
Dynamic routes for the frontend service.
"""

import json
import requests
from datetime import datetime, timedelta
from flask import Blueprint, request, render_template, session

from app_config.config_service import ConfService as cfgserv
from misc import generate_unique_id, vct2id, scope2details
from app import form_dynamic_data

dynamic = Blueprint("dynamic", __name__, url_prefix="/dynamic")


def _requested_credentials_from_session():
    authorization_params = session.get("authorization_params", {})
    authorization_details = []

    if "authorization_details" in authorization_params:
        authorization_details.extend(
            json.loads(authorization_params["authorization_details"])
        )

    if "scope" in authorization_params:
        scope = authorization_params["scope"].split()
        authorization_details.extend(scope2details(scope))

    return authorization_details


def _fetch_lei_data(lei):
    url = f"{cfgserv.lei_api_base_url}/{lei}.jsonld"
    headers = {"Accept": "application/json"}

    cfgserv.app_logger.info(f"LEI lookup: Fetching from {url}")

    try:
        response = requests.get(url, headers=headers, timeout=10)
        cfgserv.app_logger.debug(f"LEI lookup: Request headers: {headers}")
    except requests.RequestException as e:
        cfgserv.app_logger.error(f"LEI lookup: Network error for {lei}: {str(e)}")
        return None, "LEI lookup failed"

    if response.status_code != 200:
        cfgserv.app_logger.warning(f"LEI lookup: HTTP {response.status_code} for {lei}, response body (first 200 chars): {response.text[:200]}")
        return None, "LEI record was not found (lei.info)"

    try:
        data = response.json()
        cfgserv.app_logger.debug(f"LEI lookup: Received JSON data for {lei}")
    except json.JSONDecodeError as e:
        cfgserv.app_logger.error(f"LEI lookup: JSON parse error for {lei}: {str(e)}")
        return None, "LEI response could not be parsed"

    # Extract the LegalEntity record
    legal_entity = None
    if isinstance(data, dict) and "@graph" in data:
        for item in data["@graph"]:
            if item.get("@type") == "LegalEntity":
                legal_entity = item
                break
    elif isinstance(data, dict) and data.get("@type") == "LegalEntity":
        legal_entity = data

    if not legal_entity:
        cfgserv.app_logger.error(f"LEI lookup: No LegalEntity record found in response for {lei}")
        return None, "LEI record could not be parsed (lei.info jsonld)"

    # Clean and extract relevant data
    cleaned_data = {
        "lei": legal_entity.get("leiCode", lei),
        "legal_name": legal_entity.get("legalName", {}).get("@value", ""),
        "legal_jurisdiction": legal_entity.get("legalJurisdiction", ""),
        "legal_form": legal_entity.get("legalForm", ""),
        "registration_status": legal_entity.get("entityStatus", ""),
        "issuing_country": "LEI",
        "issuing_authority": "LEI Lookup Demo Issuer",
        "version": "1.0",
    }

    cfgserv.app_logger.info(f"LEI lookup: Successfully processed data for {lei}")
    return cleaned_data, None


def _build_presentation_data(cleaned_data):
    presentation_data = {
        "lei": cleaned_data["lei"],
        "legal_name": cleaned_data["legal_name"],
        "legal_jurisdiction": cleaned_data["legal_jurisdiction"],
        "legal_form": cleaned_data["legal_form"],
        "registration_status": cleaned_data["registration_status"],
        "entityCreationDate": cleaned_data["entityCreationDate"],
    }
    return presentation_data


@dynamic.route("/lei", methods=["GET", "POST"])
def lei_form():
    session["route"] = "/dynamic/lei"
    session["version"] = "1.0"  # hardcoded as in backend
    session["country"] = "LEI"
    session["returnURL"] = cfgserv.OpenID_first_endpoint
    session["credentials_requested"] = _requested_credentials_from_session()

    if request.method == "GET":
        return render_template(
            "dynamic/lei-form.html",
            redirect_url=cfgserv.service_url + "dynamic/lei",
        )

    if "Cancelled" in request.form.keys():
        return render_template(
            "misc/auth_method.html",
            redirect_url=cfgserv.service_url,
        )

    lei = request.form.get("lei", "").strip().upper()

    if len(lei) != 20 or not lei.isalnum():
        return render_template(
            "dynamic/lei-form.html",
            redirect_url=cfgserv.service_url + "dynamic/lei",
            error="LEI must contain 20 letters or digits.",
            lei=lei,
        )

    cleaned_data, error = _fetch_lei_data(lei)
    if error:
        return render_template(
            "dynamic/lei-form.html",
            redirect_url=cfgserv.service_url + "dynamic/lei",
            error=error,
            lei=lei,
        )

    user_id = generate_unique_id()
    form_dynamic_data[user_id] = cleaned_data.copy()
    form_dynamic_data[user_id].update(
        {"expires": datetime.now() + timedelta(minutes=cfgserv.form_expiry)}
    )

    presentation_data = _build_presentation_data(cleaned_data)

    return render_template(
        "dynamic/form_authorize.html",
        presentation_data=presentation_data,
        user_id="LEI." + user_id,
        redirect_url=cfgserv.service_url + "dynamic/redirect_wallet",
    )