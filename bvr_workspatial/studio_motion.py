"""Publish editable local transforms into one isolated action slot."""
import bpy
from mathutils import Euler, Matrix, Quaternion, Vector
from .studio_scene import editable, require


def channels(obj,bone=""):
    editable(obj)
    if bone:
        require(obj.type=='ARMATURE' and bone in obj.pose.bones,"Select a pose bone")
        owner=obj.pose.bones[bone]
        require(not owner.constraints and not owner.bone.use_connect,"Choose an unconstrained free bone")
    else:
        owner=obj
    require(owner.rotation_mode!='AXIS_ANGLE',"Use quaternion or Euler rotations")
    rot='rotation_quaternion' if owner.rotation_mode=='QUATERNION' else 'rotation_euler'
    return owner,tuple(owner.path_from_id(p) if bone else p for p in ('location',rot))


def curves(action):
    require(len(action.slots)==1 and len(action.layers)==1 and len(action.layers[0].strips)==1,
            "Use a single Studio action")
    return action.layers[0].strips[0].channelbags[0].fcurves


def motion_revision(obj):
    ad=obj.animation_data
    if not ad:
        return None
    action=ad.action
    data=tuple((c.data_path,c.array_index,tuple((tuple(k.co),k.interpolation,tuple(k.handle_left),
                tuple(k.handle_right)) for k in c.keyframe_points)) for c in curves(action)) if (
                action and action.get("studio_owned")) else ()
    return (action.session_uid if action else None,ad.action_slot_handle,
            tuple((t.name,t.mute) for t in ad.nla_tracks),data)


def edit(context,obj,bone,op,frame,items,interpolation,step,raw=None,gap=None):
    owner,paths=channels(obj,bone)
    ad=obj.animation_data
    previous=ad.action if ad else None
    oldslot=ad.action_slot if ad else None
    recording=op=="Record"
    require(not ad or not ad.use_tweak_mode,"Exit NLA tweak mode")
    if previous and not recording:
        require(previous.get("studio_owned") and oldslot and previous.slots[0]==oldslot,
                "Use a Studio action. Existing animation protected")
    require(items or previous,"No keys to edit")
    action=previous.copy() if previous and not recording else bpy.data.actions.new("Studio "+obj.name)
    archive=None
    try:
        action["studio_owned"]=True
        if not action.slots:
            action.slots.new("OBJECT",obj.name)
            action.layers.new("Studio").strips.new(type="KEYFRAME")
        slot=action.slots[0]
        strip=action.layers[0].strips[0]
        if items:
            prevrot=None
            for f,matrix in items:
                loc,quat,_=matrix.decompose()
                if owner.rotation_mode=='QUATERNION':
                    if prevrot and quat.dot(prevrot)<0:
                        quat.negate()
                    rot=quat
                else:
                    rot=quat.to_euler(owner.rotation_mode,prevrot or owner.rotation_euler)
                prevrot=rot
                for path,values in zip(paths,(loc,rot)):
                    for i,x in enumerate(values):
                        require(strip.key_insert(slot,path,i,float(x),float(f)),"Key insertion failed")
        if raw is not None:
            action["studio_samples"]=raw
            if gap:
                action["studio_gap"]=gap
        found=False
        affected={f for f,m in items} or {frame}
        for c in curves(action):
            if c.data_path not in paths:
                continue
            pts=c.keyframe_points
            for k in list(pts):
                if k.co.x not in affected:
                    continue
                found=True
                if op=="Delete key":
                    pts.remove(k)
                    break
                if op=="Move key":
                    require(all(p.co.x!=frame+step for p in pts),"Destination already keyed")
                    k.co.x+=step
                k.interpolation=interpolation
            c.update()
        require(found,"No matching key here")
        ad=obj.animation_data_create()
        if previous and recording:
            require(oldslot is not None,"Previous action has no active slot")
            archive=ad.nla_tracks.new()
            archive.name="Studio previous pass"
            archive.mute=True
            backup=archive.strips.new(previous.name,int(previous.frame_range[0]),previous)
            backup.action_slot=oldslot
        ad.action=action
        ad.action_slot=slot
        context.scene.frame_set(frame)
        require(ad.action==action and ad.action_slot==slot,"Action ownership changed")
    except Exception:
        if ad:
            ad.action=previous
            if oldslot:
                ad.action_slot=oldslot
            if archive:
                ad.nla_tracks.remove(archive)
        if not action.users:
            bpy.data.actions.remove(action)
        raise


def ghost_lines(obj,frame):
    ad=obj.animation_data
    if not ad or not ad.action or not ad.action.get("studio_owned"):
        return []
    channels=curves(ad.action)
    axes={c.array_index:c for c in channels if c.data_path=='location'}
    angles={c.array_index:c for c in channels if c.data_path in ('rotation_quaternion','rotation_euler')}
    if len(axes)!=3:
        return []
    times=sorted({p.co.x for p in axes[0].keyframe_points if p.co.x!=frame},key=lambda t:abs(t-frame))
    corners=[Vector(p) for p in obj.bound_box]
    result=[]
    for t in times[:2]:
        offset=Vector([axes[i].evaluate(t) for i in range(3)])
        values=tuple(angles[i].evaluate(t) for i in range(len(angles)))
        if len(values)==4:
            rotation=Quaternion(values)
        elif len(values)==3 and obj.rotation_mode not in ('QUATERNION','AXIS_ANGLE'):
            rotation=Euler(values,obj.rotation_mode)
        else:
            rotation=obj.matrix_world.to_quaternion()
        pose=Matrix.LocRotScale(offset,rotation,obj.scale)
        for i,j in ((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)):
            result.extend(pose@corners[k] for k in (i,j))
    return result
