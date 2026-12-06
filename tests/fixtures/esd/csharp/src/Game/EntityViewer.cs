using System.Collections;
using UnityEngine;

namespace Game;

public struct EntityId { public int Index; public int Generation; }

public class Entity { public bool IsInvulnerable; }

public sealed class SceneManager
{
    public static SceneManager Instance;
    public bool TryGetEntity(EntityId id, out Entity e) { e = null; return false; }
}

public sealed class EntityViewer : MonoBehaviour
{
    [SerializeField] private Renderer _renderer;
    private EntityId _id;
    private static readonly int FlashId = Shader.PropertyToID("_Flash");

    public IEnumerator HitFlash()
    {
        if (!SceneManager.Instance.TryGetEntity(_id, out Entity e)) yield break;
        _renderer.material.SetFloat(FlashId, 1f);
        yield return new WaitForSeconds(0.1f);
        _renderer.material.SetFloat(FlashId, e.IsInvulnerable ? 0.5f : 0f);
    }
}
