package exp5_subject

import rego.v1

# METADATA
# title: SLSA provenance for the resolved image
# description: Require a SLSA v1 in-toto statement with the resolved SHA-256 subject.
# custom:
#   short_name: resolved_digest
deny contains result if {
    not matching_subject
    result := {"code": "exp5_subject.resolved_digest", "msg": "No SLSA v1 subject matches the resolved image digest"}
}

matching_subject if {
    parts := split(input.image.ref, "@sha256:")
    count(parts) == 2
    some envelope in input.attestations
    statement := envelope.statement
    statement.predicateType == "https://slsa.dev/provenance/v1"
    some signed_subject in statement.subject
    signed_subject.digest.sha256 == parts[1]
}
