(function () {
  'use strict';
  const {mount, line, group, rect, dot, repeat, bands} = window.ACComposition;
  const renderer = mount(({intro, title, kicker, captions}) => {
    const ink='#171833',mist='#f4e4fa',lilac='#ac98c8';
    const panel=repeat(7,i=>rect(34*i,0,4,656,lilac))+repeat(8,i=>rect(0,44+i*78,205,3,lilac));
    return bands(ink)+group('translate('+(-131*intro)+' 0)',panel)+
      group('translate('+(875+131*intro)+' 0)',panel)+
      dot(540,211,107,mist)+dot(571+43*intro,183,103,ink)+title(536,494,169,mist,786)+
      kicker(540,573,lilac)+captions({ink:mist,size:82,sub:'#d9caff',dy:7})+
      line('M-31 1940Q540 1580 1111 1940',lilac,4)+dot(540,1760,12,mist);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
