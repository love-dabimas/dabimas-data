import assert from "node:assert/strict";
import { test } from "node:test";
import type { HorseRecord } from "../src/features/horses/model/types";
import { createHorseSearchIndex, filterHorseRecords, sortHorseRecords } from "../src/features/search/lib/filterHorseRecords";
import { createDefaultCriteria } from "../src/features/search/model/searchCriteria";

const horse = (gender: HorseRecord["Gender"]): HorseRecord => ({
  Gender: gender, HorseId: "shared", SerialNumber: "00001", FactorFlg: "0",
  RareCd: gender === "0" ? "5" : "Z", Category: "", Category_ht: "",
  Paternal_t: "", Paternal_ht: "", Paternal_jik: "", Paternal_mig: "", Ped_All: "",
  card: {
    name: gender === "0" ? "Stallion" : "Broodmare", ability: "",
    rareBadgeClass: "", rareBadgeLabel: "", selfFactorCodes: [], pedigree: [],
    factorCounts: [[], [], []],
    stats: { runningStyle: "", growth: "", achievement: "", clemency: "", stable: "",
      potential: "", health: "", dirt: "", distanceMin: "", distanceMax: "" }
  }
});

test("nonordinary filtering excludes broodmares that share stallion IDs", () => {
  const male = horse("0"), female = horse("1");
  const records = [male, female];
  const criteria = { ...createDefaultCriteria(), rareCodes: [], nonordinaryHorseIds: ["shared"] };
  for (const source of [records, createHorseSearchIndex(records)]) {
    const filtered = filterHorseRecords(source, criteria);
    assert.deepEqual(filtered.stallions, [male]);
    assert.deepEqual(filtered.broodmares, []);
    assert.equal(filtered.total, 1);

    const unfiltered = filterHorseRecords(source, { ...criteria, nonordinaryHorseIds: null }, true);
    assert.deepEqual(unfiltered.stallions, [male]);
    assert.deepEqual(unfiltered.broodmares, [female]);
    assert.equal(unfiltered.total, 2);

    assert.equal(filterHorseRecords(source, { ...criteria, nonordinaryHorseIds: [] }).total, 0);
  }
});

test("sorts by factor, rarity, base name, then newest serial", () => {
  const make = (name: string, SerialNumber: string, RareCd = "8", FactorFlg = "1"): HorseRecord => {
    const base = horse("0");
    return { ...base, SerialNumber, RareCd, FactorFlg, card: { ...base.card, name } };
  };
  const records = [
    make("ブッシュドノエール-瓏覇-", "01472"), make("アワテンボクロース-翔獅-", "00095"),
    make("アアア", "00001", "8", "0"), make("アアア", "00002", "5"),
    make("ブッシュドノエール-翔瓏-", "02607"), make("アワテンボクロース-央天-", "02606"),
    make("アワテンボクロース1968", "00098"), make("アワテンボクロース20XX", "00099"),
  ];
  assert.deepEqual(sortHorseRecords(records).map((record) => record.SerialNumber),
    ["02606", "00099", "00098", "00095", "02607", "01472", "00002", "00001"]);
});
