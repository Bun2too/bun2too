"""Read-only checks for CI targets. Never print credentials or API response bodies."""
import datetime
import time
import argparse
from contextlib import contextmanager
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


def trace(event, **fields):
    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    print(f"[{stamp}] {event} {json.dumps(fields, sort_keys=True)}", flush=True)


def trace_context(env):
    names = ('GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT', 'GITHUB_SHA', 'GITHUB_REF_NAME',
             'DEPLOY_ENVIRONMENT', 'TF_CLOUD_ORGANIZATION', 'TF_WORKSPACE',
             'RAILWAY_PROJECT_ID', 'RAILWAY_ENVIRONMENT_ID', 'POSTGRES_SERVICE_ID',
             'CREWAI_SERVICE_ID', 'N8N_SERVICE_ID')
    trace('Deployment context', **{name: env.get(name) for name in names})
    trace('Credential presence', **{name: bool(env.get(name, '').strip()) for name in
                                  ('TF_API_TOKEN', 'RAILWAY_API_TOKEN', 'RAILWAY_PROJECT_TOKEN', 'POSTGRES_PASSWORD')})


@contextmanager
def api_check(label):
    """Report the operation, never exception text or response bodies containing secrets."""
    started = time.monotonic()
    trace(f"Checking {label}")
    try:
        yield
    except HTTPError as exc:
        hint = {
            401: "Check the selected GitHub environment's token and its expiration.",
            403: "Request forbidden; this alone does not identify a bad token. "
                 "Compare the successful client authentication header, selected GitHub environment secret, "
                 "and logged response headers for gateway/runner restrictions.",
            404: "Check target names/IDs and token access; inaccessible resources may return 404.",
            429: "API rate limit reached; retry later.",
        }.get(exc.code, "Check the API service status and runner access.")
        raise ValueError(f"{label}: HTTP {exc.code}. {hint}") from None
    except (TimeoutError, URLError):
        raise ValueError(f"{label}: network/TLS/DNS error or timeout from this runner.") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError(f"{label}: response was not valid JSON.") from None
    except KeyError as exc:
        # Only report known schema keys; arbitrary exception text may contain secrets.
        field = exc.args[0] if exc.args else None
        known = {"data", "attributes", "execution-mode", "project", "environments",
                 "services", "edges", "node", "id", "name"}
        detail = f"missing field '{field}'" if field in known else "missing required field"
        raise ValueError(f"{label}: unexpected JSON response ({detail}).") from None
    except (TypeError, AttributeError):
        raise ValueError(f"{label}: unexpected JSON response (null or wrong field type).") from None
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from None
    finally:
        trace("Check finished", check=label, duration_seconds=round(time.monotonic() - started, 3))
    trace(f"Passed {label}")


# Identify this automation explicitly rather than relying on Python-urllib's default.
API_USER_AGENT = "crew-team-deployment-preflight/1.0"


def response_metadata(headers, token):
    """Allowlist support/debug headers; never dump cookies or authentication headers."""
    if headers is None:
        return {}
    result = {}
    for key in ('Content-Type', 'Server', 'CF-Ray', 'CF-Mitigated', 'X-Request-ID', 'Retry-After'):
        value = headers.get(key)
        if isinstance(value, str):
            result[key.lower()] = value.replace(token, '[REDACTED]')[:200] if token else value[:200]
    return result


def request_json(url, token, payload=None, *, token_header="Authorization", bearer=True):
    data = None if payload is None else json.dumps(payload).encode()
    token_value = "Bearer " + token if bearer else token
    request = Request(url, data=data, headers={
        token_header: token_value,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": API_USER_AGENT,
    })
    details = {}
    if payload is not None:
        details['query'] = payload.get('query')
        details['variables'] = {key: value for key, value in payload.get('variables', {}).items()
                                if key in ('id', 'projectId', 'environmentId', 'serviceId')}
    trace('API request', method=request.get_method(), url=url, timeout_seconds=30,
          authentication=f'{token_header}: [REDACTED]', user_agent=API_USER_AGENT, **details)
    started = time.monotonic()
    try:
        with urlopen(request, timeout=30) as response:
            trace('API response', status=getattr(response, 'status', None),
                  headers=response_metadata(getattr(response, 'headers', None), token),
                  duration_seconds=round(time.monotonic() - started, 3))
            result = json.load(response)
            if isinstance(result, dict) and result.get('errors'):
                errors = result['errors']
                trace('API reported errors', count=len(errors) if isinstance(errors, list) else None,
                      response_body='omitted')
            return result
    except HTTPError as exc:
        trace('API response', status=exc.code,
              headers=response_metadata(exc.headers, token),
              duration_seconds=round(time.monotonic() - started, 3))
        raise
    except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        trace('API failure', error_type=type(exc).__name__,
              duration_seconds=round(time.monotonic() - started, 3))
        raise


def request_railway_json(url, token, payload=None):
    """Use the project-scoped token header documented by Railway."""
    return request_json(url, token, payload, token_header="Project-Access-Token", bearer=False)


def check(env, request=None):
    # Tests can inject one fake transport for all providers. Production uses
    # HCP's bearer token and Railway's project-scoped token header separately.
    hcp_request = request or request_json
    railway_request = request or request_railway_json
    expected = {"main": "production", "qa": "qa"}.get(env.get("GITHUB_REF_NAME"))
    if not expected or env.get("DEPLOY_ENVIRONMENT") != expected:
        raise ValueError("Branch/environment mapping is invalid")
    required = ["RAILWAY_API_TOKEN", "RAILWAY_PROJECT_TOKEN", "POSTGRES_PASSWORD", "TF_API_TOKEN",
                "TF_CLOUD_ORGANIZATION", "RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID",
                "POSTGRES_SERVICE_ID", "CREWAI_SERVICE_ID", "N8N_SERVICE_ID", "TF_WORKSPACE"]
    for name in required:
        if not env.get(name, "").strip():
            raise ValueError(f"Missing {name}; configure it in the selected GitHub environment")
    org = quote(env["TF_CLOUD_ORGANIZATION"], safe="")
    workspace = quote(env["TF_WORKSPACE"], safe="")
    with api_check(f"HCP workspace GET /api/v2/organizations/{org}/workspaces/{workspace}"):
        hcp = hcp_request(f"https://app.terraform.io/api/v2/organizations/{org}/workspaces/{workspace}",
                          env["TF_API_TOKEN"])
        attributes = hcp["data"]["attributes"]
        mode = attributes["execution-mode"]
        # Only emit known enum/boolean values, never arbitrary API response content.
        reported_mode = mode if isinstance(mode, str) and mode in ("local", "remote", "agent") else "unknown/null"
        overwrites = attributes.get("setting-overwrites") or {}
        override = overwrites.get("execution-mode") if isinstance(overwrites, dict) else None
        reported_override = str(override).lower() if type(override) is bool else "unavailable"
        print(f"HCP execution-mode={reported_mode}; "
              f"setting-overwrites.execution-mode={reported_override}", flush=True)
        if mode != "local":
            raise ValueError(
                f"HCP returned execution-mode={reported_mode}; required local. "
                "Set the HCP workspace execution mode to Local; GitHub runs Terraform. "
                f"Verify the saved workspace setting at https://app.terraform.io/app/{org}"
                f"/workspaces/{workspace}/settings/general and compare a fresh API read.")
    railway_url = "https://backboard.railway.com/graphql/v2"
    with api_check("Railway project token scope lookup POST https://backboard.railway.com/graphql/v2"):
        result = railway_request(railway_url, env["RAILWAY_PROJECT_TOKEN"], {
            "query": "query { projectToken { projectId environmentId } }",
        })
        data = result.get("data") or {}
        scope = data.get("projectToken")
        if result.get("errors") or not isinstance(scope, dict):
            raise ValueError("Railway project token scope lookup failed; check the token and project ID")
        trace('Railway project token scope', expected_environment=expected,
              project_matches=scope.get("projectId") == env["RAILWAY_PROJECT_ID"],
              environment_matches=scope.get("environmentId") == env["RAILWAY_ENVIRONMENT_ID"])
        if scope.get("projectId") != env["RAILWAY_PROJECT_ID"]:
            raise ValueError("Railway project token does not belong to the configured project")
        if scope.get("environmentId") != env["RAILWAY_ENVIRONMENT_ID"]:
            raise ValueError("Railway project token environment does not match the selected branch environment")

    if env["POSTGRES_SERVICE_ID"] in (env["CREWAI_SERVICE_ID"], env["N8N_SERVICE_ID"]):
        raise ValueError("Postgres, CrewAI and n8n must target different services")
    if env["CREWAI_SERVICE_ID"] == env["N8N_SERVICE_ID"]:
        raise ValueError("CrewAI and n8n must target different services")

    scheduled_services = (
        ("CREWAI_SERVICE_ID", "crewai-microservice"),
        ("N8N_SERVICE_ID", "n8n-orchestrator"),
    )
    for service_id_key, expected_name in scheduled_services:
        service_id = env[service_id_key]
        with api_check(f"Railway {expected_name} sleep setting lookup"):
            result = railway_request(railway_url, env["RAILWAY_PROJECT_TOKEN"], {
                "query": """query($serviceId: String!, $environmentId: String!) {
                  serviceInstance(serviceId: $serviceId, environmentId: $environmentId) {
                    serviceName sleepApplication
                  }
                }""",
                "variables": {"serviceId": service_id,
                              "environmentId": env["RAILWAY_ENVIRONMENT_ID"]},
            })
            data = result.get("data") or {}
            instance = data.get("serviceInstance")
            if result.get("errors") or not isinstance(instance, dict):
                raise ValueError(f"Railway {expected_name} service/environment lookup failed")
            if instance.get("serviceName") != expected_name:
                raise ValueError(f"Railway service ID for {expected_name} resolved to an unexpected service")
            sleeping = instance.get("sleepApplication")
            if type(sleeping) is not bool:
                raise ValueError(f"Railway {expected_name} sleepApplication setting is unavailable")
            trace('Railway scheduled service sleep setting', service=expected_name,
                  sleep_application=sleeping)
            if sleeping:
                raise ValueError(f"Railway {expected_name} has sleepApplication=true; disable Serverless for scheduled work")


def check_postgres_variables(env, request=None):
    """Verify Railway configuration after apply, without exposing variable values.

    This does not establish that a running database has restarted or is healthy.
    """
    for name in ("RAILWAY_API_TOKEN", "RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID",
                 "POSTGRES_SERVICE_ID", "POSTGRES_PASSWORD"):
        if not env.get(name, "").strip():
            raise ValueError(f"Missing {name}; cannot verify Postgres configuration")
    # Post-apply verification uses the account/workspace token used by the
    # Railway provider; the project token is limited to preflight reads.
    railway_request = request or request_json
    with api_check("Railway Postgres variables lookup POST https://backboard.railway.com/graphql/v2"):
        result = railway_request("https://backboard.railway.com/graphql/v2", env["RAILWAY_API_TOKEN"], {
            "query": """query($projectId: String!, $environmentId: String!, $serviceId: String!) {
              variablesForServiceDeployment(projectId: $projectId,
                environmentId: $environmentId, serviceId: $serviceId)
            }""",
            "variables": {
                "projectId": env["RAILWAY_PROJECT_ID"],
                "environmentId": env["RAILWAY_ENVIRONMENT_ID"],
                "serviceId": env["POSTGRES_SERVICE_ID"],
            },
        })
        data = result.get("data") or {}
        variables = data.get("variablesForServiceDeployment")
        if result.get("errors") or not isinstance(variables, dict):
            raise ValueError("Railway Postgres variable lookup failed; check API access and service/environment IDs")
        password = variables.get("POSTGRES_PASSWORD")
        if not isinstance(password, str) or not password.strip():
            raise ValueError("Railway POSTGRES_PASSWORD is missing, empty or unavailable through the API. "
                             "Check the selected Postgres service's Variables and Terraform apply; "
                             "sealed values cannot be verified through this check.")
        if password != env["POSTGRES_PASSWORD"]:
            raise ValueError("Railway POSTGRES_PASSWORD does not match this GitHub environment's secret. "
                             "Check the Terraform target and applied changes.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-postgres", action="store_true",
                        help="Read back Postgres password configuration after Terraform apply")
    args = parser.parse_args()
    trace("Deployment diagnostics v3")
    trace_context(os.environ)
    try:
        if args.verify_postgres:
            check_postgres_variables(os.environ)
        else:
            check(os.environ)
    except (HTTPError, URLError, TimeoutError, KeyError, TypeError, json.JSONDecodeError):
        print("::error::Deployment API check failed. Check HCP/Railway access and target configuration.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print("::error::" + str(exc), file=sys.stderr)
        return 1
    if args.verify_postgres:
        print("Railway Postgres password configuration matches the selected environment. "
              "Check the latest runtime logs separately to confirm database readiness.")
    else:
        print("Deployment environment, Railway targets and HCP workspace verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
