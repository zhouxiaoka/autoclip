(function () {
  'use strict';
  const {mount, line, group, rect, dot, repeat, bands} = window.ACComposition;
  const renderer = mount(({f, title, captions}) => {
    const leaf='#444d29',straw='#f1e4bc';
    const reeds=repeat(9,i=>group('translate('+(10+17*i)+' 650) rotate('+(-18+3*i+2*Math.sin(f.t+i))+')',
      rect(0,-430+i*25,4,430-i*25,leaf)+rect(-8,-505+i*25,20,90,i%2?leaf:'#a87742',10)));
    return bands(straw)+reeds+group('translate(1080 0) scale(-1 1)',reeds)+
      dot(541,211,72,'#d77c50')+line('M450 244H635M419 264H657',straw,7)+
      title(540,461,149,leaf,622)+
      captions({size:80,ink:leaf,sub:'#71402a'})+
      repeat(4,i=>line('M'+(389+i*26)+' '+(1751+17*i)+'h'+(294-i*52),leaf,3));
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
