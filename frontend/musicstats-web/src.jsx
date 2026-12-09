import React, {useEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import Chart from 'chart.js/auto'
import './style.css'

const periods = {day:'День', week:'Неделя', month:'Месяц', year:'Год', all:'Всё время'}
const names = {TRACK_STARTED:'Начало', TRACK_CHANGED:'Смена', PLAYBACK_PAUSED:'Пауза', PLAYBACK_RESUMED:'Продолжение', TRACK_ENDED:'Вероятное окончание', PLAYBACK_STOPPED:'Остановка'}
const fmt = new Intl.NumberFormat('ru-RU')
function Plot({values,labels,title}) {
  const ref = useRef(null)
  useEffect(() => {
    const chart = new Chart(ref.current, {type:'bar', data:{labels,datasets:[{label:'Прослушивания',data:values,backgroundColor:'#397865',borderRadius:3}]},
      options:{maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{y:{beginAtZero:true,ticks:{precision:0}}}}})
    return () => chart.destroy()
  }, [values, labels])
  return <section><h2>{title}</h2><div className="plot"><canvas ref={ref} aria-label={title} role="img"/></div></section>
}
function Rows({title,rows,empty='Пока нет данных'}) {
  return <section><h2>{title}</h2>{rows.length ? <ul>{rows.map(([label,value],i)=><li key={i}><span>{label}</span><b>{value}</b></li>)}</ul> : <p>{empty}</p>}</section>
}
function artistDuration(milliseconds) {
  const seconds = Math.floor(milliseconds / 1000)
  if (seconds === 0) return '< 1 с'
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  const rest = seconds % 60
  return [hours && fmt.format(hours) + ' ч', minutes && minutes + ' мин', rest && rest + ' с'].filter(Boolean).join(' ')
}
function Artists({artists, query, onQueryChange}) {
  const search = query.trim().toLocaleLowerCase('ru-RU')
  const shown = artists.filter(({artist}) => artist.toLocaleLowerCase('ru-RU').includes(search))
  return <section>
    <h2>Исполнители</h2>
    <input className="artist-search" type="search" aria-label="Найти исполнителя"
      placeholder="Найти исполнителя" value={query} onChange={event => onQueryChange(event.target.value)} />
    {shown.length ? <div className="artist-results">
      <table className="artist-table">
        <thead><tr><th scope="col">Исполнитель</th><th scope="col">Прослушивания</th><th scope="col">Время</th></tr></thead>
        <tbody>{shown.map(({artist,count,listened_ms}) => <tr key={artist}>
          <th scope="row">{artist}</th><td>{fmt.format(count)}</td><td>{artistDuration(listened_ms)}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p>{search ? 'Исполнитель не найден' : 'Пока нет данных'}</p>}
  </section>
}
function App() {
  const [period,P]=useState('week'),[device,D]=useState(''),[revision,R]=useState(0)
  const [data,set]=useState(null),[error,E]=useState('')
  const [artistQuery,setArtistQuery]=useState('')
  useEffect(()=>{
    const request=new AbortController()
    const get=async path=>{const res=await fetch('/api/v1/'+path,{signal:request.signal}); if(!res.ok) throw Error('HTTP '+res.status); return res.json()}
    const filter=new URLSearchParams(device?{device_id:device}:{})
    const stats=new URLSearchParams(filter); stats.set('period',period);stats.set('tz',Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC')
    E('');set(null)
    Promise.all([get('stats?'+stats),get('events?'+filter),get('devices')]).then(([s,h,d])=>set({s,h,d})).catch(e=>{if(!request.signal.aborted) E(e.message)})
    return ()=>request.abort()
  },[period,device,revision])
  const s=data?.s
  return <><header><span>MusicStats</span><button onClick={()=>R(revision+1)}>Обновить</button></header>
  <h1>Моя музыка</h1><nav>{Object.entries(periods).map(([v,n])=><button key={v} aria-pressed={period===v} onClick={()=>P(v)}>{n}</button>)}
  <select aria-label="Устройство" value={device} onChange={e=>D(e.target.value)}><option value="">Все устройства</option>{(data?.d || (device?[device]:[])).map(d=><option key={d}>{d}</option>)}</select></nav>
  {error?<p role="alert">Сервер недоступен · {error}</p>:!s?<p>Загрузка…</p>:<>
  <div className="metrics">{[['Время',fmt.format(Math.round(s.listened_ms/60000))+' мин'],['Прослушивания',s.listens],['Уникальные треки',s.unique_tracks],['Исполнители',s.unique_artists],['Вероятные скипы',s.skips],['Полные',s.complete+' / '+s.started],['Повторы',s.repeats+' / '+s.listens]].map(([k,v])=><div key={k}><small>{k}</small><strong>{v}</strong></div>)}</div>
  <div className="grid"><Rows title="Топ треков" rows={s.top_tracks.map(t=>[[t.artist,t.title].filter(Boolean).join(' — '),t.count])}/>
  <Artists artists={s.artist_stats ?? []} query={artistQuery} onQueryChange={setArtistQuery}/>
  <Plot title="По часу начала" values={s.hours} labels={s.hours.map((_,i)=>i)}/>
  <Plot title="По дню недели" values={s.weekdays} labels={['Пн','Вт','Ср','Чт','Пт','Сб','Вс']}/>
  <Rows title="Календарь прослушиваний" rows={Object.entries(s.calendar).reverse()}/>
  <Rows title="Устройства" rows={Object.entries(s.devices)}/>
  <Rows title="Новые треки" rows={s.new_tracks.map(t=>[t.title,t.artist])}/>
  <Rows title="Новые исполнители" rows={s.new_artists.map(a=>[a,''])}/>
  <Rows title="Любимый исполнитель месяца" rows={Object.entries(s.months).reverse()}/>
  <Rows title="Последние скипы" rows={s.skip_positions.map(t=>[t.title,t.position_ms==null?'Позиция неизвестна':Math.floor(t.position_ms/1000)+' с'])}/></div>
  <Rows title="Последние 50 событий · все даты" rows={data.h.map(e=>[[e.artist,e.title,names[e.event_type]].filter(Boolean).join(' · '),new Date(e.occurred_at).toLocaleString('ru-RU')])}/>
  </>}</>
}
createRoot(document.getElementById('root')).render(<App/>)
