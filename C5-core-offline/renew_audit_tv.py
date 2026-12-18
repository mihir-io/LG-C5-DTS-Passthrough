"""Compare the diagnostic history from before this session, never clear it."""
def session_lines(rawlog):
    first=None
    items=[]
    for line in rawlog.decode("ascii","replace").splitlines():
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
        if not m:
            require("earc_route: " not in line,"missing driver timestamp")
            continue
        at=int(m[1])*1000000+int(m[2])
        if first is None:first=at
        if at>=AUDIT_START and "earc_route: " in line:
            items.append(line.split("earc_route: ",1)[1].strip())
    # Losing any of the current session is still a rollover. The independent
    # removal check already verifies timed restore and unload in that case.
    require(first is not None and first<AUDIT_START,"current audio log rolled over")
    return items
