(function () {
  'use strict';
  const {mount, path, group, rect, dot, repeat, bands} = window.ACComposition;
  const renderer = mount(({intro, beat, title, kicker, captions}) => {
    const plum='#271437', lime='#dfed4b';
    const staff = repeat(5,i=>rect(-80,354+50*i,1280,5,plum));
    const notes = repeat(4,i=>group('translate('+(169+i*220)+' '+(528-41*(i%3))+')',
      path('M0 0v-128l78 19v25l-68 -17V0Z',plum) +
      group('rotate(-14) scale(1.41 1)',dot(-22,0,29,plum))));
    return bands(lime,plum) + group('rotate(-6 540 410) translate('+(-23*intro)+' 12)',staff+notes) +
      title(74,247,170,plum,635,'start',true) + kicker(975,153,plum,230,'end') +
      captions({ink:lime,size:83,dx:-30,dy:0}) +
      repeat(18,i => rect(98+49*i,1786,21,14+75*Math.sin(Math.PI*(i+1)/19)*beat,i%3?lime:'#f891cc'));
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
