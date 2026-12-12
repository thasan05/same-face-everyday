import sharp from "sharp";

export interface SanitizedVariant {
  bytes: Buffer;
  width: number;
  height: number;
}

/**
 * Same contract as the engine's generate_sanitized_variants(): apply the EXIF rotation,
 * drop every metadata block (GPS, device, EXIF, XMP, ICC), and re-encode as JPEG at
 * 1600 px (display) and 480 px (thumbnail) on the long edge.
 */
export async function makePublicVariants(raw: Buffer): Promise<{ display: SanitizedVariant; thumbnail: SanitizedVariant }> {
  const render = async (maxDim: number, quality: number): Promise<SanitizedVariant> => {
    // sharp writes no metadata unless .withMetadata()/.keepMetadata() is called.
    const { data, info } = await sharp(raw, { failOn: "error" })
      .rotate()
      .resize({ width: maxDim, height: maxDim, fit: "inside", withoutEnlargement: true })
      .flatten({ background: "#000000" })
      .jpeg({ quality, progressive: true, mozjpeg: true })
      .toBuffer({ resolveWithObject: true });
    return { bytes: data, width: info.width, height: info.height };
  };
  const [display, thumbnail] = await Promise.all([render(1600, 88), render(480, 82)]);
  return { display, thumbnail };
}

export async function assertDecodableImage(raw: Buffer): Promise<void> {
  const meta = await sharp(raw).metadata();
  if (!meta.width || !meta.height) {
    throw new Error("Uploaded file is not a readable image");
  }
}
