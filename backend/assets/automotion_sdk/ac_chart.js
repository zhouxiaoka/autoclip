/* AutoMotion v8 ACChart — Editorial Axis Domain, Narrow-Spread Baseline Break & Bar Geometry. */
(function (global) {
  'use strict';

  function niceStep(rawSpan, targetTicks) {
    var ticks = Math.max(2, Number(targetTicks) || 4);
    var span = Math.max(1e-6, Math.abs(Number(rawSpan) || 1));
    var rough = span / ticks;
    var exp = Math.floor(Math.log(rough) / Math.LN10);
    var base = Math.pow(10, exp);
    var frac = rough / base;
    var niceFrac = 10;
    if (frac <= 1.0) niceFrac = 1;
    else if (frac <= 2.0) niceFrac = 2;
    else if (frac <= 2.5) niceFrac = 2.5;
    else if (frac <= 5.0) niceFrac = 5;
    return niceFrac * base;
  }

  function cleanFloat(x) {
    return Number(Number(x).toPrecision(12));
  }

  function formatAxisLabel(val, unit, decimals) {
    var dec = decimals;
    if (dec === null || dec === undefined) {
      var absV = Math.abs(val);
      if (Math.abs(val - Math.round(val)) < 1e-6) dec = 0;
      else if (absV >= 10) dec = 1;
      else dec = 2;
    }
    return Number(val).toFixed(dec) + String(unit || '');
  }

  function buildTicks(minVal, maxVal, step) {
    var out = [];
    var s = Math.max(1e-9, step);
    var cur = minVal;
    var guard = 0;
    while (cur <= maxVal + s * 1e-4 && guard < 16) {
      out.push(cleanFloat(cur));
      cur += s;
      guard++;
    }
    if (out.length < 2) {
      out = [cleanFloat(minVal), cleanFloat(maxVal)];
    }
    return out;
  }

  function computeAxisDomain(values, options) {
    var opts = options || {};
    var threshold = opts.baselineBreakRatio !== undefined ? Number(opts.baselineBreakRatio) : 1.18;
    var forceZero = Boolean(opts.forceZero);
    var tickCount = Math.max(2, Number(opts.tickCount) || 4);
    var unit = opts.unit !== undefined ? String(opts.unit) : '';
    var decimals = opts.decimals !== undefined ? opts.decimals : null;

    var nums = [];
    if (Array.isArray(values)) {
      for (var i = 0; i < values.length; i++) {
        var v = Number(values[i]);
        if (v === v && isFinite(v)) nums.push(v);
      }
    }

    if (!nums.length) {
      return {
        min: 0,
        max: 100,
        dataMin: 0,
        dataMax: 100,
        ratio: 1,
        brokenBaseline: false,
        isBaselineBroken: false,
        baselineValue: 0,
        baselineLabel: formatAxisLabel(0, unit, decimals),
        ticks: [0, 25, 50, 75, 100],
      };
    }

    var vMin = nums[0];
    var vMax = nums[0];
    for (var j = 1; j < nums.length; j++) {
      if (nums[j] < vMin) vMin = nums[j];
      if (nums[j] > vMax) vMax = nums[j];
    }

    var ratio = vMin > 0 ? vMax / vMin : Infinity;
    var shouldBreak = !forceZero && vMin > 0 && ratio < threshold;

    var domainMin = 0;
    var domainMax = 100;
    var step = 25;

    if (shouldBreak) {
      var spread = Math.max(vMax - vMin, Math.abs(vMax) * 0.04, 1e-4);
      var rawMin = Math.max(vMin * 0.25, vMin - spread * 0.9);
      var rawMax = vMax + spread * 0.45;
      step = niceStep(rawMax - rawMin, tickCount);
      domainMin = cleanFloat(Math.floor(rawMin / step) * step);
      if (domainMin <= 0) {
        domainMin = cleanFloat(Math.max(step * 0.5, vMin * 0.75));
      }
      if (domainMin >= vMin) {
        domainMin = cleanFloat(Math.max(vMin * 0.5, vMin - step));
      }
      domainMax = cleanFloat(Math.ceil(rawMax / step) * step);
      if (domainMax <= vMax) {
        domainMax = cleanFloat(domainMax + step);
      }
    } else if (vMin >= 0) {
      domainMin = 0;
      var paddedMax = vMax > 0 ? vMax * 1.12 : 10;
      step = niceStep(paddedMax, tickCount);
      domainMax = cleanFloat(Math.ceil(paddedMax / step) * step);
      if (domainMax <= vMax) domainMax = cleanFloat(domainMax + step);
    } else {
      var lo = vMin * 1.1;
      var hi = Math.max(0, vMax * 1.1);
      step = niceStep(hi - lo, tickCount);
      domainMin = cleanFloat(Math.floor(lo / step) * step);
      domainMax = cleanFloat(Math.ceil(hi / step) * step);
    }

    var ticks = buildTicks(domainMin, domainMax, step);
    var baseLabel = formatAxisLabel(domainMin, unit, decimals);

    return {
      min: domainMin,
      max: domainMax,
      dataMin: vMin,
      dataMax: vMax,
      ratio: isFinite(ratio) ? Number(ratio.toFixed(4)) : null,
      brokenBaseline: shouldBreak,
      isBaselineBroken: shouldBreak,
      baselineValue: domainMin,
      baselineLabel: baseLabel,
      ticks: ticks,
    };
  }

  function valueToRatio(val, domain) {
    var dMin = domain && domain.min !== undefined ? Number(domain.min) : 0;
    var dMax = domain && domain.max !== undefined ? Number(domain.max) : 100;
    var span = dMax - dMin;
    if (span <= 0) return 0;
    var r = (Number(val) - dMin) / span;
    return r < 0 ? 0 : (r > 1 ? 1 : r);
  }

  function scaleY(val, domain, bottomPx, topPx) {
    var b = Number(bottomPx);
    var t = Number(topPx);
    return b + (t - b) * valueToRatio(val, domain);
  }

  function barRect(val, domain, x, width, bottomPx, topPx, progress01) {
    var p = progress01 === undefined ? 1 : Math.max(0, Math.min(1, Number(progress01)));
    var b = Number(bottomPx);
    var fullH = Math.max(0, (b - Number(topPx)) * valueToRatio(val, domain));
    var h = fullH * p;
    return {
      x: Number(x),
      y: Number((b - h).toFixed(2)),
      width: Number(width),
      height: Number(h.toFixed(2)),
    };
  }

  function baselineBreakGlyphPath(x, y, size) {
    var cx = Number(x) || 0;
    var cy = Number(y) || 0;
    var s = size === undefined ? 7 : Number(size);
    return (
      'M ' + (cx - s).toFixed(1) + ',' + (cy - s * 0.8).toFixed(1) +
      ' L ' + (cx + s * 0.4).toFixed(1) + ',' + (cy - s * 0.25).toFixed(1) +
      ' L ' + (cx - s * 0.4).toFixed(1) + ',' + (cy + s * 0.25).toFixed(1) +
      ' L ' + (cx + s).toFixed(1) + ',' + (cy + s * 0.8).toFixed(1)
    );
  }

  global.ACChart = {
    computeAxisDomain: computeAxisDomain,
    valueToRatio: valueToRatio,
    scaleY: scaleY,
    barRect: barRect,
    baselineBreakGlyphPath: baselineBreakGlyphPath,
    formatAxisLabel: formatAxisLabel,
  };
})(typeof window !== 'undefined' ? window : globalThis);
