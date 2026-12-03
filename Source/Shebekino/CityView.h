#pragma once
#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "CityView.generated.h"

class UMaterialInterface;
class UStaticMesh;
struct FCityRenderState;

UCLASS()
class ACityView : public AActor
{
    GENERATED_BODY()
public:
    ACityView();
    virtual ~ACityView() override;
    bool Open();
    void Stream(const FVector& Eye, bool bArrived = false);
    int32 LiveCells() const;
private:
    TSharedPtr<FCityRenderState> Data;
    UPROPERTY() TArray<TObjectPtr<UObject>> Assets;
    UPROPERTY() TObjectPtr<USceneComponent> Anchor;
    UStaticMesh* BuildPrototype(int32 Id);
    void LoadCell(int32 Id, bool bFar);
    void UnloadCell(int32 Id);
};
