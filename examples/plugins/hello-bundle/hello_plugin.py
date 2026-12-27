def apply(ctx, greeting="Hello from the tutorial bundle", service_name="hello-bundle", **config):
    ctx.provide(service_name, lambda name: f"{greeting}, {name}!")