(function () {
  'use strict';
  const {mount, path, group, rect, dot, repeat, wash} = window.ACComposition;
  const renderer = mount(({intro, title, captions}) => {
    const cream='#fff2cf',red='#b12c21';
    const check = repeat(24,i=>rect(i*45,0,45,45,i%2?red:cream));
    const tools = group('rotate(-39)',rect(-7,-16,14,126,cream,7) +
      group('scale(1 1.25)',dot(0,-44,33,cream))) +
      group('rotate(39)',path('M-30 -92H-19V-41H-6V-92H6V-41H19V-92H30V-35Q30 -17 7 -12V105H-7V-12Q-30 -17 -30 -35Z',cream));
    return wash('#35110e') + check + group('translate(0 1875)',check) +
      group('translate(520 165) rotate('+(-22+26*intro)+') scale(.8)',tools) +
      title(525,346,111,cream) + rect(0,1289,1080,586,cream) +
      group('translate(0 1289) scale(1 .6)',check) +
      captions({y:1426,ink:red,sub:'#48221b',size:66,dy:20});
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
