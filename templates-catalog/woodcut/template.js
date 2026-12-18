(function () {
  'use strict';
  const {mount, path, line, rect, repeat, wash} = window.ACComposition;
  const renderer = mount(({intro, progress, title, captions}) => {
    const paper='#f9edce',black='#162920';
    const hatch=repeat(38,i=>rect(i*30,1770-22*Math.sin(i*.52+progress*5),10,200,paper));
    return wash(black)+title(534,281,174,paper,850,'middle',true)+
      repeat(7,i=>line('M'+(395+i*45)+' 330v'+(26+27*intro*(i%3)),paper,4))+
      path('M0 1276Q389 1350 1080 1230V1920H0Z',black)+hatch+
      captions({size:77,ink:paper,sub:'#c9dcbc',dy:16});
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
