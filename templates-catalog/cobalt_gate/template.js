(function () {
  'use strict';
  const {mount, path, line, group, rect, repeat, wash} = window.ACComposition;
  const renderer = mount(({intro, title, kicker, captions}) => {
    const cobalt='#122e81',porcelain='#f9f3da';
    const arch=path('M0 728V0H1080V728H1001V618A461 461 0 0 0 79 618V728Z',cobalt);
    const rings=repeat(4,i=>line('M'+(12+15*i)+' 710V618A'+(528-i*15)+' '+(528-i*15)+' 0 0 1 '+(1068-15*i)+' 618V710',porcelain,2));
    return wash('#0c1648')+group('translate(0 '+(-80*(1-intro))+')',arch+rings)+
      title(525,474,155,porcelain,713)+kicker(528,548,porcelain,540)+
      rect(0,1289,1080,631,cobalt)+
      captions({size:81,ink:porcelain,sub:'#c7daff'})+
      repeat(5,i=>line('M'+(14+i*15)+' 1713v275M'+(1066-i*15)+' 1713v275',porcelain));
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
