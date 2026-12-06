using System.Collections;
using System.Collections.Generic;
using UnityEngine;

namespace Game.View;

public sealed class EntityViewer : MonoBehaviour
{
    [SerializeField] private Renderer _renderer;
    public EntityId Id;
    private static readonly int FlashId = Shader.PropertyToID("_Flash");

    public IEnumerator HitFlash()
    {
        if (!SceneManager.Instance.TryGetEntity(Id, out EntitySlot e)) yield break;
        _renderer.material.SetFloat(FlashId, 1f);
        yield return new WaitForSeconds(0.1f);
        _renderer.material.SetFloat(FlashId, e.Invulnerable ? 0.5f : 0f);
    }

    public IEnumerator HitFlashFixed()
    {
        if (!SceneManager.Instance.TryGetEntity(Id, out EntitySlot e)) yield break;
        _renderer.material.SetFloat(FlashId, 1f);
        yield return new WaitForSeconds(0.1f);
        if (!SceneManager.Instance.TryGetEntity(Id, out e)) yield break;
        _renderer.material.SetFloat(FlashId, e.Invulnerable ? 0.5f : 0f);
    }
}

public sealed class ViewerRegistry
{
    private readonly List<EntityViewer> _views = new List<EntityViewer>();

    public void Reconcile(EntitySlot[] entities)
    {
        foreach (var v in _views)
        {
            if (SceneManager.Instance.TryGetEntity(v.Id, out EntitySlot e))
                v.transform.position = new Vector3(e.Position, 0f, 0f);
        }
    }
}
