// S-06 (blueprint F.6; D-107): a photo is made smaller on the phone before
// it is sent, so a seller on a prepaid data bundle does not pay to upload a
// 5 MB camera file. This is only a saving: the server still checks every
// upload itself (its size limit, that the bytes are a picture), decodes it,
// strips everything but the pixels and draws its own sizes (D-062). Nothing
// here is trusted, and when anything goes wrong the original file is sent
// unchanged for the server to judge.

// PROVISIONAL (P-107-5, D-107): the longest side a photo keeps on the phone.
// The server's largest size is 1,600 pixels (problem evidence), so nothing the
// server keeps is lost.
export const SHRINK_LONGEST_SIDE = 1600;
// PROVISIONAL (P-107-5, D-107): JPEG quality on the phone; a photo already
// within the side and under this size is sent as it is.
export const SHRINK_QUALITY = 0.82;
export const SHRINK_SKIP_BELOW_BYTES = 400_000;

/** How small a photo becomes, and which are small enough as they are. */
export type Shrinking = { side: number; quality: number; skipBelow: number };
const PRODUCT: Shrinking = { side: SHRINK_LONGEST_SIDE, quality: SHRINK_QUALITY, skipBelow: SHRINK_SKIP_BELOW_BYTES };
/** PROVISIONAL (P-156-1, D-156): a photo of a shop's paper. An A4 page 3,000 pixels high has
 * about 250 for each inch, so the smallest print on a licence stays easy to read; it is also
 * the most that MarkX keeps of a picture. */
export const PAPER: Shrinking = { side: 3000, quality: 0.85, skipBelow: 1_500_000 };

const PICTURES = new Set(["image/jpeg", "image/png", "image/webp"]);

export type ShrinkPlan =
  | { shrink: false; reason: "not_a_picture" | "already_small" }
  | { shrink: true; width: number; height: number; type: "image/jpeg" | "image/webp" };

/** What to do with one photo, from its type, size in bytes and pixel size.
 * Pure, so it is tested without a browser. A JPEG stays a JPEG; a PNG or
 * WebP becomes WebP, which keeps transparency (a shop's logo). */
export function shrinkPlan(file: { type: string; size: number }, pixels: { width: number; height: number }, to: Shrinking = PRODUCT): ShrinkPlan {
  if (!PICTURES.has(file.type) || pixels.width <= 0 || pixels.height <= 0) {
    return { shrink: false, reason: "not_a_picture" };
  }
  const longest = Math.max(pixels.width, pixels.height);
  if (longest <= to.side && file.size <= to.skipBelow) {
    return { shrink: false, reason: "already_small" };
  }
  const scale = Math.min(1, to.side / longest);
  return {
    shrink: true,
    width: Math.max(1, Math.round(pixels.width * scale)),
    height: Math.max(1, Math.round(pixels.height * scale)),
    type: file.type === "image/jpeg" ? "image/jpeg" : "image/webp",
  };
}

/** The file to send: the smaller one, only when the browser really made the
 * type that was asked for (a browser that cannot write WebP answers PNG). */
export function chooseUpload<T extends { type: string; size: number }>(original: T, shrunk: T | null, wanted: string): T {
  if (!shrunk || shrunk.type !== wanted || shrunk.size <= 0) return original;
  return shrunk.size < original.size ? shrunk : original;
}

/** The new file's name: the same name with the extension of its new type. */
export function shrunkName(name: string, type: string): string {
  const extension = type === "image/jpeg" ? "jpg" : "webp";
  const stem = name.replace(/\.[A-Za-z0-9]{1,5}$/, "") || "photo";
  return `${stem}.${extension}`;
}

type Drawable = { source: CanvasImageSource; width: number; height: number; free: () => void };

async function asBitmap(file: File): Promise<Drawable> {
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  return { source: bitmap, width: bitmap.width, height: bitmap.height, free: () => bitmap.close() };
}

/** As a picture of a page: a browser then reads a camera's photo at about the size at which
 * it is drawn, which needs half the memory (50 megapixels: 190 MB and not 370, D-156). It is
 * turned upright by the browser, or refused here where a browser would not do that. */
async function asPicture(file: File): Promise<Drawable> {
  if (!CSS.supports("image-orientation", "from-image")) throw new Error("not turned upright");
  const url = URL.createObjectURL(file);
  const free = () => URL.revokeObjectURL(url);
  try {
    const picture = new Image();
    await new Promise((come, fail) => {
      picture.onload = come;
      picture.onerror = fail;
      picture.src = url;
    });
    return { source: picture, width: picture.naturalWidth, height: picture.naturalHeight, free };
  } catch (error) {
    free();
    throw error;
  }
}

async function drawnSmaller(file: File, read: (file: File) => Promise<Drawable>, to: Shrinking): Promise<File> {
  const { source, width, height, free } = await read(file);
  try {
    const plan = shrinkPlan(file, { width, height }, to);
    if (!plan.shrink) return file;
    const canvas = document.createElement("canvas");
    canvas.width = plan.width;
    canvas.height = plan.height;
    const context = canvas.getContext("2d");
    if (!context) return file;
    context.imageSmoothingQuality = "high";
    context.drawImage(source, 0, 0, plan.width, plan.height);
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, plan.type, to.quality));
    // A small phone's memory is given back at once.
    canvas.width = canvas.height = 0;
    const shrunk = blob ? new File([blob], shrunkName(file.name, blob.type), { type: blob.type, lastModified: file.lastModified }) : null;
    return chooseUpload(file, shrunk, plan.type);
  } finally {
    free();
  }
}

/** In the browser: the photo made smaller, or the original when it is small
 * already, cannot be read, or would not get smaller. Never throws. The
 * picture is drawn upright (the camera's rotation applied), which also
 * leaves its location and camera data behind. */
export async function shrinkPhoto(file: File, to: Shrinking = PRODUCT): Promise<File> {
  if (typeof document === "undefined") return file;
  // The first way needs less memory, which counts for a paper: it stays large. Each is the
  // other's way out.
  for (const read of to === PAPER ? [asPicture, asBitmap] : [asBitmap, asPicture]) {
    try {
      const smaller = await drawnSmaller(file, read, to);
      if (smaller !== file || !PICTURES.has(file.type) || file.size <= to.skipBelow) return smaller;
    } catch {
      // the other way, or the photo as it is
    }
  }
  return file;
}

/** The same form with its photo field shrunk, ready for `sendForm`. */
export async function withShrunkPhoto(form: FormData, field = "file"): Promise<FormData> {
  const value = form.get(field);
  if (!(value instanceof File) || value.size === 0) return form;
  const smaller = await shrinkPhoto(value);
  if (smaller === value) return form;
  form.set(field, smaller, smaller.name);
  return form;
}

/** `withShrunkPhoto` for a field that holds several photos (a seller's
 * product suggestion, D-113): each is made smaller the same way, in order. */
export async function withShrunkPhotos(form: FormData, field = "photos"): Promise<FormData> {
  const files = form.getAll(field).filter((value): value is File => value instanceof File && value.size > 0);
  const smaller = await Promise.all(files.map((file) => shrinkPhoto(file)));
  form.delete(field);
  for (const file of smaller) form.append(field, file, file.name);
  return form;
}
