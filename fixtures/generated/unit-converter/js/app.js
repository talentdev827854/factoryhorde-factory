"use strict";

(function () {
  const KM_PER_MILE = 1.609344;
  const ERROR_TEXT = "Enter a number";
  const DECIMAL_NUMBER = /^[+-]?(\d+\.?\d*|\.\d+)$/;

  function parseNumber(raw) {
    const text = raw.trim();
    if (!DECIMAL_NUMBER.test(text)) {
      return null;
    }
    const value = Number(text);
    return Number.isFinite(value) ? value : null;
  }

  function kilometresToMiles(kilometres) {
    return kilometres / KM_PER_MILE;
  }

  function milesToKilometres(miles) {
    return miles * KM_PER_MILE;
  }

  function formatConversion(value, fromUnit, toUnit, convert) {
    return value + " " + fromUnit + " = " + convert(value).toFixed(2) + " " + toUnit;
  }

  function showResult(resultArea, text, isError) {
    resultArea.textContent = text;
    resultArea.classList.toggle("is-error", isError);
  }

  function wireConverter(resultArea, converter) {
    const input = document.getElementById(converter.inputId);
    const button = document.getElementById(converter.buttonId);

    function run() {
      const value = parseNumber(input.value);
      if (value === null) {
        showResult(resultArea, ERROR_TEXT, true);
        return;
      }
      const text = formatConversion(value, converter.fromUnit, converter.toUnit, converter.convert);
      showResult(resultArea, text, false);
    }

    button.addEventListener("click", run);
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        run();
      }
    });
  }

  const resultArea = document.getElementById("result");
  if (!resultArea) {
    return;
  }

  wireConverter(resultArea, {
    inputId: "km",
    buttonId: "to-miles",
    fromUnit: "km",
    toUnit: "mi",
    convert: kilometresToMiles
  });
  wireConverter(resultArea, {
    inputId: "mi",
    buttonId: "to-km",
    fromUnit: "mi",
    toUnit: "km",
    convert: milesToKilometres
  });
})();
