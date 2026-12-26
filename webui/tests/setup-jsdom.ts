import { bootstrapUiSlots } from "../src/slots/bootstrap";

bootstrapUiSlots();

/** jsdom gaps that Lexical touches during selection commits. */
const emptyRect = (): DOMRect =>
  ({
    x: 0,
    y: 0,
    width: 0,
    height: 0,
    top: 0,
    left: 0,
    bottom: 0,
    right: 0,
    toJSON: () => ({}),
  }) as DOMRect;

if (typeof Range !== "undefined") {
  const rangeProto = Range.prototype as Range & {
    getBoundingClientRect?: () => DOMRect;
    getClientRects?: () => DOMRectList;
  };
  if (rangeProto.getBoundingClientRect === undefined) {
    rangeProto.getBoundingClientRect = emptyRect;
  }
  if (rangeProto.getClientRects === undefined) {
    rangeProto.getClientRects = () => [] as unknown as DOMRectList;
  }
}