# The chat in our look (vertical 3, step 9): LibreChat's own image with brand/ and one stylesheet added.
# Nothing is rebuilt from source and vendor/ is not touched. compose/stack.override.yml builds this in place
# of the stack's librechat:latest, with the repository root as the build context so that brand/ is in reach.
#
# The base is pinned by digest: v0.8.7, the image the stack pulled as librechat:latest on 3 December
# (docs/timings.md). chat.css names classes and variables of that version. To move to a newer LibreChat,
# change the digest here and look at the chat beside brand/preview.html again.
FROM ghcr.io/danny-avila/librechat@sha256:c5db3331b845e1f289f8d04c0c77936c4bbe372f76730a804abc1c37e44d23a9

# brand/ as it is, served at /brand/ as the console serves it, and our stylesheet beside the page.
COPY --chown=node:node brand/ /app/client/dist/brand/
COPY --chown=node:node compose/librechat-brand/chat.css /app/client/dist/chat-look.css

# Two edits to the page LibreChat serves:
# 1. The three stylesheets are linked last in the head, after LibreChat's own, so ours win. The ?v= is a hash
#    of their contents: LibreChat lets a browser keep a stylesheet for two days, and a changed look must not
#    wait that long.
# 2. The theme is set to dark before the app starts. brand/ has one theme, and LibreChat's dark styles hang on
#    a class its own code sets, which no stylesheet can switch on.
# The build fails if either edit did not land.
RUN v="$(cat /app/client/dist/brand/fonts.css /app/client/dist/brand/tokens.css /app/client/dist/chat-look.css | sha256sum | cut -c1-12)" \
 && sed -i \
      -e "s#<head>#<head><script>localStorage.setItem('color-theme','dark')</script>#" \
      -e "s#</head>#<link rel=\"stylesheet\" href=\"brand/fonts.css?v=$v\"><link rel=\"stylesheet\" href=\"brand/tokens.css?v=$v\"><link rel=\"stylesheet\" href=\"chat-look.css?v=$v\"></head>#" \
      /app/client/dist/index.html \
 && grep -q "color-theme','dark'" /app/client/dist/index.html \
 && grep -q "chat-look.css?v=$v" /app/client/dist/index.html
