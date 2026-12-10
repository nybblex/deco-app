import { hasFilters, itemFilters, parseItemSearch } from "./search";

const UUID = "11111111-2222-4333-8444-555555555555";
const UUID2 = "11111111-2222-4333-8444-666666666666";

describe("filtros ↔ URL", () => {
  it("lee los filtros válidos y descarta lo demás", () => {
    const s = parseItemSearch({
      q: " esfera ",
      cat: UUID,
      tags: [UUID, "no-es-un-id", UUID2, UUID],
      mode: "all",
      status: "archived",
      units: "1",
      sort: "-rental_price",
      page: "3",
    });
    expect(s).toEqual({
      q: "esfera",
      cat: UUID,
      tags: [UUID, UUID2],
      mode: "all",
      status: "archived",
      units: true,
      sort: "-rental_price",
      page: 3,
    });
  });

  it("los defaults no van a la URL", () => {
    const s = parseItemSearch({
      status: "active",
      sort: "name",
      mode: "any",
      page: "1",
      units: "0",
      cat: "x",
    });
    expect(Object.values(s).filter((v) => v !== undefined)).toEqual([]);
    expect(hasFilters(s)).toBe(false);
  });

  it("un tag solo (no array) también vale", () => {
    expect(parseItemSearch({ tags: UUID }).tags).toEqual([UUID]);
  });

  it("URL → filtros de la API con sus defaults", () => {
    expect(itemFilters(parseItemSearch({ q: "arco", tags: [UUID] }))).toEqual({
      q: "arco",
      category_id: undefined,
      tags: [UUID],
      tags_mode: "any",
      status: "active",
      track_units: undefined,
      sort: "name",
    });
  });
});
