package orders_authz

import rego.v1

default allow := false

valid_principal if {
    input.principal != null
    input.principal.principal_id == input.request.principal_id
}

is_agent if {
    input.principal.role == "agent"
}

is_read if {
    input.request.action == "read"
}

is_orders_agent if {
    input.request.resource == "orders_agent"
}

region_matches if {
    is_string(input.principal.region)
    input.principal.region != ""
    input.request.region == input.principal.region
}

allow if {
    valid_principal
    is_agent
    is_read
    is_orders_agent
    region_matches
}

reason := "UNKNOWN_PRINCIPAL" if {
    not valid_principal
} else := "ROLE_DENIED" if {
    not is_agent
} else := "ACTION_DENIED" if {
    not is_read
} else := "RESOURCE_DENIED" if {
    not is_orders_agent
} else := "REGION_DENIED" if {
    not region_matches
} else := "ALLOW_REGION"

region := input.principal.region if {
    allow
}
