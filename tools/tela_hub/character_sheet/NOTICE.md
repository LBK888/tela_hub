# Tela Hub integration

Source https://github.com/ukr8b3g-cmyk/H3-Character-Sheet-Designer at 3be40ad73b94af0ce203e5e969cd9108b473a146.
This package contains the MiniMax image prompt and layout compiler and its Python dependencies. The package entry point, layout_image and guide_13 have been adapted to omit the ComfyUI bindings, Pillow rendering and all artwork. Tela Hub draws its own guides.

# Licensing scope and artwork notice

The MIT grant in [LICENSE](LICENSE) covers only original code and documentation for which ukr8b3g-cmyk holds the applicable rights. It does not relicense third-party material.

## Images and artwork

The following are outside that MIT grant:

- `web/assets/mannequin-atlas.png` (Git blob `35dd5fabbe138b7b181b89d55432a6e53d0e9c34`).
- Artwork, including the SVG fallback artwork in `web/avatar.js`, and images/screenshots embedded in or linked from the README and documentation.
- User-provided references and generated outputs.

The source code implementing display/layout functionality is distinct from rights in the depicted artwork. No separate image license or complete chain of rights was established by this documentation update. Inclusion in this repository does not by itself grant permission to reuse depicted characters, designs or other third-party content. Confirm applicable rights before reuse or redistribution.

## External components

ComfyUI, MiniMax H3 models, dependencies and external services retain their own licenses and terms. The repository's MIT grant does not extend to them or guarantee rights in generated content. Preserve applicable original licenses, attribution and notices when redistributing third-party material.
