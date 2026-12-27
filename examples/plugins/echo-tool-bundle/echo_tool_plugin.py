def apply(ctx, prefix="tutorial", **config):
    tools = ctx.get("tools")
    if tools is None:
        return
    from miniharness.core.tools import Tool

    def execute(args, _exec):
        return {"text": f"{prefix}: {args['message']}"}

    tools.register(
        Tool(
            name="bundle_echo",
            description="Echo a message (tutorial path bundle).",
            parameters={
                "type": "object",
                "properties": {"message": {"type": "string"}},
                "required": ["message"],
            },
            output={"type": "object", "properties": {"text": {"type": "string"}}},
            execute=execute,
        )
    )